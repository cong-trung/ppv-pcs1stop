"""The services wired together (what the pages and the scheduler share)."""
from __future__ import annotations

from dataclasses import dataclass

from .clock import Clock, utcnow
from .program_bins_pyuber import PyUberProgramBinsService
from .workerhub_paths import WorkerHubPathCheckService


@dataclass
class Services:
    program_bins: PyUberProgramBinsService
    path_checks: WorkerHubPathCheckService

    @classmethod
    def create(
        cls,
        *,
        program_bins: PyUberProgramBinsService | None = None,
        path_checks: WorkerHubPathCheckService | None = None,
        clock: Clock = utcnow,
    ) -> Services:
        return cls(
            program_bins=program_bins or PyUberProgramBinsService(clock=clock),
            path_checks=path_checks or WorkerHubPathCheckService(),
        )
