"""Shared fixtures: a clock the tests move by hand, and wired-up services."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from services import Services


class FakeClock:
    """``clock()`` returns "now"; ``advance(...)`` moves it."""

    def __init__(self) -> None:
        self.now = datetime(2025, 1, 6, 8, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def services(clock: FakeClock) -> Services:
    return Services.create(clock=clock)
