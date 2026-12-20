"""Tests for keeping recent data when the myUplink cloud has a short hiccup (#267)."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

import custom_components.myuplink as myuplink
from custom_components.myuplink import STALE_DATA_GRACE, MyUplinkDataFetcher

START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def clock(monkeypatch):
    """Control dt_util.utcnow() as seen by the integration."""
    now = {"t": START}
    monkeypatch.setattr(myuplink.dt_util, "utcnow", lambda: now["t"])
    return now


def response_error(status: int) -> aiohttp.ClientResponseError:
    """Build a ClientResponseError with the given HTTP status."""
    return aiohttp.ClientResponseError(MagicMock(), (), status=status)


def fetcher_with(*results) -> MyUplinkDataFetcher:
    """Create a fetcher whose API returns or raises the given results in order."""
    api = MagicMock()
    api.get_systems = AsyncMock(side_effect=list(results))
    return MyUplinkDataFetcher(api)


@pytest.mark.parametrize(
    "error",
    [TimeoutError(), aiohttp.ServerDisconnectedError(), response_error(503)],
)
def test_transient_error_keeps_recent_data(clock, error):
    """A timeout, dropped connection or 5xx shortly after a success keeps the data."""
    fetcher = fetcher_with(["systems"], error)

    assert asyncio.run(fetcher()) == ["systems"]
    clock["t"] = START + timedelta(minutes=5)
    assert asyncio.run(fetcher()) == ["systems"]


def test_error_after_grace_period_fails(clock):
    """Data older than STALE_DATA_GRACE is not reused."""
    fetcher = fetcher_with(["systems"], TimeoutError())

    asyncio.run(fetcher())
    clock["t"] = START + STALE_DATA_GRACE
    with pytest.raises(UpdateFailed, match="Timeout"):
        asyncio.run(fetcher())


def test_grace_period_counts_from_last_success(clock):
    """Repeated errors do not extend the grace period."""
    fetcher = fetcher_with(["systems"], TimeoutError(), TimeoutError())

    asyncio.run(fetcher())
    clock["t"] = START + timedelta(minutes=15)
    assert asyncio.run(fetcher()) == ["systems"]
    clock["t"] = START + timedelta(minutes=25)
    with pytest.raises(UpdateFailed):
        asyncio.run(fetcher())


def test_error_without_previous_data_fails(clock):
    """The first refresh still fails so setup can retry."""
    fetcher = fetcher_with(aiohttp.ServerDisconnectedError())

    with pytest.raises(UpdateFailed, match="Error communicating"):
        asyncio.run(fetcher())


def test_client_error_status_is_not_hidden(clock):
    """A 4xx response is not treated as transient."""
    fetcher = fetcher_with(["systems"], response_error(401))

    asyncio.run(fetcher())
    with pytest.raises(UpdateFailed, match="Wrong credentials"):
        asyncio.run(fetcher())


def test_success_after_error_returns_fresh_data(clock):
    """New data replaces the kept data as soon as the cloud answers again."""
    fetcher = fetcher_with(["old"], TimeoutError(), ["new"])

    asyncio.run(fetcher())
    asyncio.run(fetcher())
    assert asyncio.run(fetcher()) == ["new"]
