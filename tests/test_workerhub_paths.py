from __future__ import annotations

import io
import json
import urllib.error
from typing import Any

import pytest

from config import Settings
from services.workerhub_paths import (
    WorkerHubConfig,
    WorkerHubError,
    WorkerHubPathCheckService,
    WorkerHubTimeout,
    check_kind,
    summarize,
)


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        return None


def _make_service(
    responses: list[dict[str, Any] | Exception],
    *,
    poll_interval_s: float = 2.0,
    timeout_s: float = 60.0,
) -> tuple[WorkerHubPathCheckService, list[dict[str, Any]], list[float]]:
    calls: list[dict[str, Any]] = []
    sleeps: list[float] = []
    now = [0.0]

    def fake_opener(req, timeout=None):
        calls.append(
            {
                "method": req.get_method(),
                "url": req.full_url,
                "headers": dict(req.header_items()),
                "body": json.loads(req.data.decode("utf-8")) if req.data else None,
            }
        )
        nxt = responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return _FakeResponse(nxt)

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    cfg = WorkerHubConfig(
        base_url="http://hub.example.com:8008",
        token="test-secret-token",
        poll_interval_s=poll_interval_s,
        timeout_s=timeout_s,
    )
    svc = WorkerHubPathCheckService(
        cfg,
        sleep=fake_sleep,
        monotonic=lambda: now[0],
        opener=fake_opener,
    )
    return svc, calls, sleeps


def test_submit_poll_and_parse_all_ok():
    p1 = r"M:\pcs\prod\workflows\SST_ReplaceVCTIM.xml"
    p2 = r"M:\pcs\prod\workflows\SST_FollowRFC.xml"
    report = {
        "product": "SST",
        "total": 2,
        "existing": 2,
        "missing": 0,
        "errors": 0,
        "all_exist": True,
        "results": [
            {"original_path": p1, "mapped_path": r"\\ssfile2.ss.intel.com\sst_rms\...", "exists": True, "error": None},
            {"original_path": p2, "mapped_path": r"\\ssfile2.ss.intel.com\sst_rms\...", "exists": True, "error": None},
        ],
    }
    svc, calls, sleeps = _make_service(
        [
            {"id": "task-1", "status": "queued", "attempts": []},
            {"id": "task-1", "status": "running", "attempts": []},
            {
                "id": "task-1",
                "status": "succeeded",
                "attempts": [{"exit_code": 0, "stdout": json.dumps(report), "stderr": "", "stdout_truncated": False}],
            },
        ]
    )

    result = svc.check_paths([p1, p2, p1], product="SST")

    assert result == {p1: "OK", p2: "OK"}
    assert sleeps == [2.0, 2.0]
    assert len(calls) == 3
    assert calls[0]["method"] == "POST"
    assert calls[0]["url"] == "http://hub.example.com:8008/api/app/tasks"
    assert calls[0]["headers"]["Authorization"] == "Bearer test-secret-token"
    body = calls[0]["body"]
    assert body["type"] == "execute_script"
    assert body["script_id"] == "272b1d1c-af2d-405f-b244-368e352151da"
    assert body["script_version"] == "1.0.2"
    assert body["worker_group"] == "ppv-pcs1stop-workers"
    assert body["parameters"] == {"paths": [p1, p2], "product": "SST"}
    assert body["idempotency_key"].startswith("pcs1stop-")
    assert calls[1]["method"] == "GET"
    assert calls[1]["url"] == "http://hub.example.com:8008/api/app/tasks/task-1"


def test_failed_status_with_valid_stdout_still_returns_ok_and_not_found():
    """Section 5: exit code 1 -> WorkerHub marks task 'failed', but stdout has the per-path JSON report."""
    p1 = r"M:\pcs\prod\workflows\exists.xml"
    p2 = r"M:\pcs\prod\workflows\missing.xml"
    p3 = r"M:\pcs\prod\workflows\denied.xml"
    report = {
        "product": "HST",
        "total": 3,
        "existing": 1,
        "missing": 1,
        "errors": 1,
        "all_exist": False,
        "results": [
            {"original_path": p1, "exists": True, "error": None},
            {"original_path": p2, "exists": False, "error": None},
            {"original_path": p3, "exists": False, "error": "Access denied"},
        ],
    }
    svc, _, _ = _make_service(
        [
            {"id": "task-2", "status": "queued"},
            {
                "id": "task-2",
                "status": "failed",
                "failure_category": "nonzero_exit",
                "attempts": [
                    {"number": 1, "exit_code": 1, "stdout": "", "stderr": "retry", "stdout_truncated": False},
                    {"number": 2, "exit_code": 1, "stdout": json.dumps(report), "stderr": "", "stdout_truncated": False},
                ],
            },
        ]
    )

    result = svc.check_paths([p1, p2, p3], product="HST")

    assert result == {
        p1: "OK",
        p2: "Not found",
        p3: "Failed: Access denied",
    }


def test_truncated_or_empty_stdout_raises_error():
    svc, _, _ = _make_service(
        [
            {
                "id": "task-3",
                "status": "failed",
                "failure_category": "script_error",
                "attempts": [
                    {"exit_code": 1, "stdout": '{"partial":', "stderr": "boom", "stdout_truncated": True},
                ],
            }
        ]
    )
    with pytest.raises(WorkerHubError, match="boom"):
        svc.check_paths([r"M:\a.xml"], product="SST")


def test_timeout_raises_workerhub_timeout():
    svc, _, _ = _make_service(
        [
            {"id": "task-4", "status": "queued"},
            {"id": "task-4", "status": "running"},
            {"id": "task-4", "status": "running"},
        ],
        poll_interval_s=2.0,
        timeout_s=4.0,
    )
    with pytest.raises(WorkerHubTimeout, match="task-4"):
        svc.check_paths([r"M:\a.xml"], product="SST")


def test_http_error_raises_workerhub_error():
    err = urllib.error.HTTPError(
        "http://hub.example.com:8008/api/app/tasks",
        401,
        "Unauthorized",
        {},
        io.BytesIO(b'{"detail":"invalid token"}'),
    )
    svc, _, _ = _make_service([err])
    with pytest.raises(WorkerHubError, match="HTTP 401"):
        svc.check_paths([r"M:\a.xml"], product="SST")


def test_empty_paths_makes_no_http_call():
    svc, calls, _ = _make_service([])
    assert svc.check_paths(["", "   "], product="SST") == {}
    assert calls == []


def test_summarize_and_check_kind():
    assert check_kind("OK") == "ok"
    assert check_kind("Not found") == "bad"
    assert check_kind("Failed: err") == "warn"
    assert check_kind("Timeout: err") == "warn"
    assert check_kind("Checking...") == "wait"
    assert summarize(["OK", "OK", "Not found", "Failed: x"]) == "2 OK, 1 not found, 1 failed"


def test_settings_reads_workerhub_env_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKERHUB_URL", "http://center.intel.com:8008/")
    monkeypatch.setenv("WORKERHUB_APP_TOKEN", "my-bearer-token")
    settings = Settings(tmp_path / "config.json")
    assert settings.workerhub_url == "http://center.intel.com:8008"
    assert settings.workerhub_token == "my-bearer-token"
    assert settings.workerhub_script_id == "272b1d1c-af2d-405f-b244-368e352151da"
    assert settings.workerhub_script_version == "1.0.2"
    assert settings.workerhub_worker_group == "ppv-pcs1stop-workers"
