"""Verify that a list of workflow paths exist, mapping M: for SST / HST.

Python 3.12+ standard library only. Designed for WorkerHub execution via the
``WORKERHUB_PARAMETERS_FILE`` environment variable.

Expected parameters JSON::

    {
        "product": "SST",
        "paths": [
            "M:\\\\pcs\\\\prod\\\\workflows\\\\SST_ReplaceVCTIM.xml",
            "M:\\\\pcs\\\\prod\\\\workflows\\\\SST_FollowRFC.xml"
        ]
    }

A single ``"path"`` string is also accepted for compatibility.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DRIVE_MAP: dict[str, dict[str, str]] = {
    "SST": {"M": r"\\ssfile2.ss.intel.com\sst_rms"},
    "HST": {"M": r"\\ssfile2.ss.intel.com\hst_rms"},
}
_DRIVE_PATH = re.compile(r"^(?P<drive>[A-Za-z]):(?P<rest>[\\/].*)?$")


def normalize_product(product: Any) -> str | None:
    if product is None:
        return None
    if not isinstance(product, str):
        raise ValueError(f"'product' must be a string (SST or HST), got {type(product).__name__}")
    cleaned = product.strip().upper()
    if not cleaned:
        return None
    if cleaned not in DRIVE_MAP:
        allowed = ", ".join(sorted(DRIVE_MAP))
        raise ValueError(f"Unsupported product {product!r}; expected one of: {allowed}")
    return cleaned


def map_drive_path(path: str, product: str | None) -> str:
    if product is None:
        return path
    match = _DRIVE_PATH.match(path.strip())
    if match is None:
        return path
    target = DRIVE_MAP.get(product, {}).get(match.group("drive").upper())
    if target is None:
        return path
    rest = (match.group("rest") or "").replace("/", "\\").lstrip("\\")
    return f"{target}\\{rest}" if rest else target


def extract_paths(parameters: dict[str, Any]) -> list[str]:
    if "paths" in parameters:
        raw_paths = parameters["paths"]
        if not isinstance(raw_paths, list) or not all(isinstance(p, str) for p in raw_paths):
            raise ValueError("'paths' must be a list of path strings")
        return raw_paths
    if "path" in parameters:
        raw_path = parameters["path"]
        if not isinstance(raw_path, str):
            raise ValueError("'path' must be a string")
        return [raw_path]
    raise ValueError("Parameters must include 'paths' (list of strings) or 'path' (string)")


def check_one_path(original_path: str, product: str | None) -> dict[str, Any]:
    mapped_path = map_drive_path(original_path, product)
    target = Path(mapped_path)
    try:
        exists = target.exists()
        is_file = target.is_file() if exists else False
        stat = target.stat() if exists else None
        size = stat.st_size if (stat is not None and is_file) else None
        modified = (
            datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
            if stat is not None
            else None
        )
        return {
            "original_path": original_path,
            "mapped_path": mapped_path,
            "exists": exists,
            "is_file": is_file,
            "size": size,
            "modified": modified,
            "error": None,
        }
    except OSError as exc:
        return {
            "original_path": original_path,
            "mapped_path": mapped_path,
            "exists": False,
            "is_file": False,
            "size": None,
            "modified": None,
            "error": str(exc),
        }


def check_paths(paths: list[str], product: str | None) -> dict[str, Any]:
    cache: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    for raw_path in paths:
        key = raw_path.strip()
        if key not in cache:
            cache[key] = check_one_path(raw_path, product)
        entry = dict(cache[key])
        entry["original_path"] = raw_path
        results.append(entry)

    existing = sum(1 for item in results if item["exists"])
    errors = sum(1 for item in results if item["error"] is not None)
    missing = len(results) - existing - errors
    return {
        "product": product,
        "total": len(results),
        "existing": existing,
        "missing": missing,
        "errors": errors,
        "all_exist": len(results) > 0 and existing == len(results) and errors == 0,
        "results": results,
    }


def main() -> int:
    parameter_file = os.environ["WORKERHUB_PARAMETERS_FILE"]
    parameters = json.loads(Path(parameter_file).read_text(encoding="utf-8"))
    product = normalize_product(parameters.get("product"))
    paths = extract_paths(parameters)
    report = check_paths(paths, product)
    print(json.dumps(report))
    return 0 if report["all_exist"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
