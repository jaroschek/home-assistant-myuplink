"""The myUplink integration."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from http import HTTPStatus
import logging

import aiohttp
import jwt

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import aiohttp_client, config_entry_oauth2_flow
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import AsyncConfigEntryAuth, MyUplink
from .const import DEFAULT_SCAN_INTERVAL, PLATFORMS, SCOPES
from .services import async_setup_services, async_unload_services

_LOGGER = logging.getLogger(__name__)

UPDATE_TIMEOUT = 60
STALE_DATA_GRACE = timedelta(minutes=20)


class MyUplinkDataFetcher:
    """Fetch myUplink data and ride out short cloud hiccups.

    The myUplink cloud sometimes answers slowly or with a 5xx for a minute or two,
    especially right after a parameter write (#267). Raising UpdateFailed then marks
    every entity unavailable for a whole scan interval. Instead, keep returning the
    last good data for up to STALE_DATA_GRACE and only fail after that.
    """

    def __init__(self, api) -> None:
        """Initialize the fetcher."""
        self._api = api
        self._data = None
        self._last_success = None

    def _keep_previous(self, err: Exception):
        """Return the previous data if it is recent enough, otherwise None."""
        if self._data is None or self._last_success is None:
            return None
        if dt_util.utcnow() - self._last_success >= STALE_DATA_GRACE:
            return None
        _LOGGER.warning(
            "myUplink did not respond (%s); keeping data from %s",
            type(err).__name__ if isinstance(err, TimeoutError) else err,
            dt_util.as_local(self._last_success).strftime("%H:%M:%S"),
        )
        return self._data

    async def __call__(self):
        """Fetch fresh data, falling back to recent data on transient errors."""
        try:
            async with asyncio.timeout(UPDATE_TIMEOUT):
                data = await self._api.get_systems()
        except aiohttp.ClientResponseError as err:
            if err.status >= 500 and (previous := self._keep_previous(err)) is not None:
                return previous
            raise UpdateFailed(f"Wrong credentials: {err}") from err
        except (TimeoutError, aiohttp.ClientError) as err:
            if (previous := self._keep_previous(err)) is not None:
                return previous
            if isinstance(err, TimeoutError):
                raise UpdateFailed(f"Timeout after {UPDATE_TIMEOUT} s") from err
            raise UpdateFailed(f"Error communicating with API: {err}") from err
        self._data = data
        self._last_success = dt_util.utcnow()
        return data


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up myUplink from a config entry."""
    implementation = (
        await config_entry_oauth2_flow.async_get_config_entry_implementation(
            hass, entry
        )
    )

    session = config_entry_oauth2_flow.OAuth2Session(hass, entry, implementation)
    auth = AsyncConfigEntryAuth(aiohttp_client.async_get_clientsession(hass), session)

    try:
        await auth.async_get_access_token()
    except aiohttp.ClientResponseError as err:
        _LOGGER.debug("API error: %s (%s)", err.code, err.message)
        if err.code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            raise ConfigEntryAuthFailed from err
        raise ConfigEntryNotReady from err
    except aiohttp.ClientError as err:
        raise ConfigEntryNotReady from err

    if set(entry.data["token"]["scope"].split(" ")) != set(SCOPES):
        raise ConfigEntryAuthFailed

    api = MyUplink(auth, f"{hass.config.language}-{hass.config.country}", entry)

    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    _LOGGER.debug(
        "Initialize coordinator with %d seconds update interval", scan_interval
    )

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name="myUplink",
        update_method=MyUplinkDataFetcher(api),
        update_interval=timedelta(seconds=scan_interval),
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    await async_setup_services(hass)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await async_unload_services(hass)

    return unload_ok


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old entry."""
    _LOGGER.debug("Migrating from version %s.%s", entry.version, entry.minor_version)

    if entry.version == 1 and entry.minor_version == 1:
        token = jwt.decode(
            entry.data["token"]["access_token"], options={"verify_signature": False}
        )
        hass.config_entries.async_update_entry(
            entry, unique_id=token["sub"], minor_version=2
        )

    _LOGGER.info(
        "Migration to version %s.%s successful", entry.version, entry.minor_version
    )

    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, config_entry: ConfigEntry, device_entry: DeviceEntry
) -> bool:
    """Remove a config entry from a device."""
    return True
