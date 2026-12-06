"""WorkerHub client for batch workflow path checks (``check-path`` / ``check_paths.py``)."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("pcs.workerhub")

TERMINAL_STATUSES = frozenset({"succeeded", "failed", "timed_out", "cancelled", "unknown"})
DEFAULT_SCRIPT_ID = "272b1d1c-af2d-405f-b244-368e352151da"
DEFAULT_SCRIPT_VERSION = "1.0.2"
DEFAULT_WORKER_GROUP = "ppv-pcs1stop-workers"


class WorkerHubError(Exception):
    """A WorkerHub submission, polling, or output parsing failure."""


class WorkerHubTimeout(WorkerHubError):
    """The WorkerHub task did not reach a terminal status before the deadline."""


@dataclass(frozen=True)
class WorkerHubConfig:
    base_url: str = ""
    token: str = ""
    script_id: str = DEFAULT_SCRIPT_ID
    script_version: str = DEFAULT_SCRIPT_VERSION
    worker_group: str = DEFAULT_WORKER_GROUP
    poll_interval_s: float = 2.0
    timeout_s: float = 60.0
    request_timeout_s: float = 15.0

    @property
    def enabled(self) -> bool:
        return bool(self.base_url.strip() and self.token.strip())


def format_entry(entry: dict[str, Any]) -> str:
    """Turn one item of ``check_paths.py``'s ``results`` list into the Check column text."""
    error = entry.get("error")
    if error:
        return f"Failed: {error}"
    return "OK" if entry.get("exists") else "Not found"


def check_kind(text: str) -> str:
    """Category of a Check column text (matches ``window.pcs.checkKind`` in pcs_grid.js)."""
    if not text:
        return ""
    if text.startswith("OK"):
        return "ok"
    if text.startswith("Not "):
        return "bad"
    if text.startswith(("Failed", "Timeout")):
        return "warn"
    return "wait"


def summarize(texts: Iterable[str]) -> str:
    """Short summary of finished Check column texts for the toast notification."""
    counts = {"ok": 0, "bad": 0, "warn": 0}
    for text in texts:
        kind = check_kind(text)
        if kind in counts:
            counts[kind] += 1
    parts: list[str] = []
    if counts["ok"]:
        parts.append(f"{counts['ok']} OK")
    if counts["bad"]:
        parts.append(f"{counts['bad']} not found")
    if counts["warn"]:
        parts.append(f"{counts['warn']} failed")
    return ", ".join(parts) if parts else "no paths"


class WorkerHubPathCheckService:
    """Submit a batch ``check-path`` task to WorkerHub, poll until completion, and parse per-path results."""

    def __init__(
        self,
        config: WorkerHubConfig | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        opener: Callable[..., Any] = urllib.request.urlopen,
    ) -> None:
        self.config = config or WorkerHubConfig()
        self._sleep = sleep
        self._monotonic = monotonic
        self._opener = opener

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.enabled:
            raise WorkerHubError("WorkerHub is not configured (set WORKERHUB_URL and WORKERHUB_APP_TOKEN).")
        url = f"{self.config.base_url.rstrip('/')}{path}"
        headers = {
            "Authorization": f"Bearer {self.config.token}",
            "Accept": "application/json",
        }
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener(req, timeout=self.config.request_timeout_s) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace").strip()
            except OSError:
                pass
            suffix = f": {detail}" if detail else ""
            raise WorkerHubError(f"WorkerHub HTTP {exc.code} on {method} {path}{suffix}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise WorkerHubError(f"Cannot reach WorkerHub ({exc})") from exc
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise WorkerHubError(f"Invalid JSON from WorkerHub on {method} {path}: {exc}") from exc
        if not isinstance(parsed, dict):
            raise WorkerHubError(f"Unexpected WorkerHub response type on {method} {path}")
        return parsed

    def submit(self, paths: list[str], product: str | None = None) -> dict[str, Any]:
        """Submit a single batch ``check-path`` task and return the initial task object."""
        params: dict[str, Any] = {"paths": paths}
        if product:
            params["product"] = product
        body = {
            "type": "execute_script",
            "script_id": self.config.script_id,
            "script_version": self.config.script_version,
            "worker_group": self.config.worker_group,
            "parameters": params,
            "resource_requirements": {},
            "idempotency_key": f"pcs1stop-{uuid.uuid4()}",
        }
        return self._request("POST", "/api/app/tasks", body)

    def get_task(self, task_id: str) -> dict[str, Any]:
        """Fetch the current task state and attempts."""
        return self._request("GET", f"/api/app/tasks/{task_id}")

    @staticmethod
    def parse_report(task: dict[str, Any]) -> dict[str, Any]:
        """Extract the JSON report from the last attempt's ``stdout`` (in both succeeded and failed states)."""
        task_id = task.get("id", "?")
        status = task.get("status", "unknown")
        attempts = task.get("attempts") or []
        if not attempts:
            raise WorkerHubError(f"Task {task_id} ended with status={status} and no attempts")
        last = attempts[-1]
        stdout = last.get("stdout") or ""
        if stdout and not last.get("stdout_truncated"):
            try:
                report = json.loads(stdout)
            except json.JSONDecodeError:
                report = None
            if isinstance(report, dict) and isinstance(report.get("results"), list):
                return report
        stderr = (last.get("stderr") or "").strip()
        category = task.get("failure_category")
        exit_code = last.get("exit_code")
        extra = f": {stderr}" if stderr else ""
        raise WorkerHubError(
            f"Task {task_id} failed (status={status}, category={category}, exit_code={exit_code}){extra}"
        )

    def check_paths(self, paths: Iterable[str], product: str | None = None) -> dict[str, str]:
        """Submit ``paths`` in one batch task, poll until completion, and return ``{path: 'OK' | 'Not found' | ...}``."""
        unique = list(dict.fromkeys(p.strip() for p in paths if p and p.strip()))
        if not unique:
            return {}
        task = self.submit(unique, product=product)
        task_id = task.get("id")
        if not task_id:
            raise WorkerHubError("WorkerHub did not return a task id")
        log.info("submitted WorkerHub check-path task %s (%d path(s), product=%s)", task_id, len(unique), product)

        deadline = self._monotonic() + self.config.timeout_s
        while task.get("status") not in TERMINAL_STATUSES:
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                raise WorkerHubTimeout(f"Task {task_id} timed out in status={task.get('status')}")
            self._sleep(min(self.config.poll_interval_s, remaining))
            task = self.get_task(task_id)

        report = self.parse_report(task)
        outcomes: dict[str, str] = {}
        for item in report["results"]:
            if not isinstance(item, dict):
                continue
            orig = str(item.get("original_path") or "").strip()
            if orig:
                outcomes[orig] = format_entry(item)
        for path in unique:
            outcomes.setdefault(path, "Failed: missing from WorkerHub report")
        log.info("WorkerHub check-path task %s finished: %s", task_id, summarize(outcomes.values()))
        return outcomes
