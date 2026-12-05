"""Fixtures shared by backend-specific regression tests."""

import pytest

from geopandas_reproject import api


@pytest.fixture
def exercise_workers(monkeypatch):
    """Keep small backend fixtures on real pools when requesting multiple jobs."""
    monkeypatch.setattr(api, "_SERIAL_COORDINATE_LIMIT", -1)
