#!/usr/bin/env python3
"""PCS 1-Stop: the pcs_die_file editor (NiceGUI) with PyUber TP-bin lookups.

    uv run app.py                     # settings come from config.json (paths, checker options, host/port)
    uv run app.py --config my.json    # use another settings file

    /           pcs_die_file editor (upload a pcs_die_file XML -> parse -> edit -> save;
                the TP Name box looks a test program's bins up through PyUber)
    /api/health liveness check
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from nicegui import app, core, ui

from config import ConfigError, Settings
from scheduler import DailyScheduler, install_scheduler
from services import (
    PyUberProgramBinsService,
    Services,
    WorkerHubConfig,
    WorkerHubPathCheckService,
)
from ui import register_pages  # our package, not nicegui.ui
from ui.common import STATIC

log = logging.getLogger("pcs.app")


def build_services(settings: Settings) -> Services:
    """Wire the application services."""
    return Services.create(
        program_bins=PyUberProgramBinsService(settings.program_bins_datasources),
        path_checks=WorkerHubPathCheckService(
            WorkerHubConfig(
                base_url=settings.workerhub_url,
                token=settings.workerhub_token,
                script_id=settings.workerhub_script_id,
                script_version=settings.workerhub_script_version,
                worker_group=settings.workerhub_worker_group,
                poll_interval_s=settings.workerhub_poll_interval,
                timeout_s=settings.workerhub_timeout,
            )
        ),
    )


def cleanup_scheduler(settings: Settings, services: Services) -> DailyScheduler | None:
    """The daily deletion of the TP-bin CSVs (``None`` when ``program_bins.cleanup_at`` is empty)."""
    at = settings.program_bins_cleanup_at
    if at is None:
        return None
    return DailyScheduler(services.program_bins.clean_out_dir, at, name="TP-bin cleanup")


class QuietSessionRace(logging.Filter):
    """python-engineio raises KeyError('Session is disconnected') when the last polling request of a browser reaches the
    server just after its tab was closed.  The browser is gone and nothing is wrong, so uvicorn's traceback for it is kept
    out of the log."""

    def filter(self, record: logging.LogRecord) -> bool:
        error = record.exc_info[1] if record.exc_info else None
        return not (isinstance(error, KeyError) and error.args == ("Session is disconnected",))


def setup_logging(settings: Settings) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    log_dir = settings.path.parent / "data"
    log_file = log_dir / "pcs1stop.log"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8"))
    except OSError as exc:  # a log file that cannot be opened must not keep the server from starting
        print(f"warning: no log file ({exc})", file=sys.stderr)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    logging.getLogger("PyUber").setLevel(logging.WARNING)  # PyUber logs SQL at INFO.
    logging.getLogger("uvicorn.error").addFilter(QuietSessionRace())


def configure_transport(settings: Settings) -> None:
    """How the browsers stay connected to the app: plain HTTP polling unless ``server.websocket`` is on."""
    app.config.socket_io_js_transports = ["websocket", "polling"] if settings.websocket else ["polling"]


def configure_compression(settings: Settings) -> None:
    """Nothing the app sends is compressed unless ``server.compression`` is on."""
    core.sio.eio.http_compression = settings.compression


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="PCS 1-Stop (NiceGUI)")
    ap.add_argument(
        "--config",
        metavar="FILE",
        help="settings file (default: config.json next to app.py)",
    )
    return ap.parse_args(argv)


def run_options(settings: Settings) -> dict:
    """The arguments ``ui.run`` is started with."""
    options = {
        "host": settings.host,
        "port": settings.port,
        "title": "PCS Die File Checker",
        "reload": False,
        "show": False,  # a server: nobody wants a browser window to pop up on it
        "show_welcome_message": False,
        "uvicorn_logging_level": "warning",
        "favicon": "🧾",
    }
    if not settings.compression:
        # NiceGUI gzips its pages by default (the socket.io engine's own gzip is switched off in configure_compression)
        options["gzip_middleware_factory"] = None
    return options


@app.get("/api/health")
def health() -> dict[str, str]:
    """Liveness endpoint."""
    return {"status": "ok", "time": datetime.now(timezone.utc).isoformat()}


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        settings = Settings(args.config)
        services = build_services(settings)
    except ConfigError as e:
        sys.exit(f"Cannot start - {e}")
    setup_logging(settings)

    app.add_static_files("/pcs", STATIC)
    register_pages(services, settings)
    cleanup = cleanup_scheduler(settings, services)
    if cleanup:
        install_scheduler(app.on_startup, app.on_shutdown, cleanup)

    if not settings.alarm_map or not Path(settings.alarm_map).is_file():
        log.warning(
            "alarm map not found (%s) - pcs_die_file validation will report errors; set paths.alarm_map in config.json",
            settings.alarm_map or "no path set",
        )
    else:
        log.info("alarm map: %s", settings.alarm_map)
    log.info(
        "TP-bin backend: PyUber (datasources %s)",
        ", ".join(settings.program_bins_datasources),
    )
    if services.path_checks.enabled:
        log.info(
            "WorkerHub path checks: enabled (%s, group=%s, script=%s@%s)",
            settings.workerhub_url,
            settings.workerhub_worker_group,
            settings.workerhub_script_id,
            settings.workerhub_script_version,
        )
    else:
        log.info("WorkerHub path checks: disabled (set WORKERHUB_URL and WORKERHUB_APP_TOKEN to enable)")
    if cleanup:
        log.info("TP-bin CSVs in %s are deleted every day at %s", services.program_bins.out_dir, cleanup.at.strftime("%H:%M"))
    else:
        log.info("TP-bin CSVs in %s are never deleted (program_bins.cleanup_at is empty)", services.program_bins.out_dir)
    log.info("listening on %s:%s", settings.host, settings.port)
    configure_transport(settings)
    configure_compression(settings)
    log.info("browsers connect by %s", "WebSocket, polling as the fallback" if settings.websocket else "HTTP polling only")
    log.info("responses are %s", "gzipped by the app" if settings.compression else "sent plain (a reverse proxy may compress them)")
    ui.run(**run_options(settings))


if __name__ in {"__main__", "__mp_main__"}:
    main()
