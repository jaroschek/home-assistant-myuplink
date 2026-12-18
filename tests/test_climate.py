"""Regression tests for myUplink smart home zone thermostats."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.climate import HVACMode
from homeassistant.const import UnitOfTemperature

from custom_components.myuplink.api import Device, System, Zone
from custom_components.myuplink.climate import (
    MyUplinkZoneClimateEntity,
    async_setup_entry,
)


@pytest.fixture
def zone() -> Zone:
    """Create a zone with the modes reported by the Novelan device in #276."""
    system = System({"systemId": "system", "name": "Home"}, MagicMock())
    device = Device({"id": "device"}, system)
    return Zone(
        {
            "zoneId": 40006,
            "name": "Living room",
            "commandOnly": False,
            "supportedModes": "off,on,heat",
            "mode": "heat",
            "temperature": 20.5,
            "setpointHeat": 21,
        },
        device,
    )


@pytest.mark.parametrize(
    "mode, field, target",
    [
        ("heat", "setpointHeat", 21),
        ("cool", "setpointCool", 23),
        ("heatcool", "setpoint", 22),
    ],
)
def test_zone_temperature_and_write(
    zone: Zone, mode: str, field: str, target: int, caplog: pytest.LogCaptureFixture
) -> None:
    """Home Assistant displays the setpoint before and after a zone write."""
    zone.raw_data.update(mode=mode, supportedModes=mode, setpointHeat=None)
    zone.raw_data[field] = target
    api = zone.device.system.api
    api.patch_zone_property = AsyncMock()
    entity = MyUplinkZoneClimateEntity(MagicMock(), zone.device, zone)
    entity.hass = MagicMock()
    entity.hass.config.units.temperature_unit = UnitOfTemperature.CELSIUS
    entity.async_write_ha_state = MagicMock()

    assert entity.state_attributes["current_temperature"] == 20.5
    assert entity.state_attributes["temperature"] == target
    asyncio.run(entity.async_set_temperature(temperature=22.5))
    api.patch_zone_property.assert_awaited_once_with("device", "40006", field, 22.5)
    assert entity.state_attributes["temperature"] == 22.5
    assert "writes the deprecated" not in caplog.text


def test_zone_fahrenheit_conversion(zone: Zone) -> None:
    """Home Assistant receives native Fahrenheit readings and converts them once."""
    zone.raw_data.update(
        supportedModes="off,heat", isCelsius=False, temperature=68, setpointHeat=77
    )
    entity = MyUplinkZoneClimateEntity(MagicMock(), zone.device, zone)
    entity.hass = MagicMock()
    entity.hass.config.units.temperature_unit = UnitOfTemperature.CELSIUS
    assert entity.state_attributes["current_temperature"] == 20
    assert entity.state_attributes["temperature"] == 25


def test_unknown_mode_does_not_break_platform_setup(zone: Zone) -> None:
    """Both zones load with only the modes Home Assistant can represent."""
    device = zone.device
    device.zones = [
        zone,
        Zone({**zone.raw_data, "zoneId": 40008, "mode": "off"}, device),
    ]
    device.system.devices = [device]
    entry = MagicMock()
    entry.runtime_data.data = [device.system]
    add_entities = MagicMock()

    asyncio.run(async_setup_entry(MagicMock(), entry, add_entities))

    heating, idle = add_entities.call_args.args[0]
    assert heating.hvac_mode == HVACMode.HEAT
    assert idle.hvac_mode == HVACMode.OFF
    assert heating.hvac_modes == idle.hvac_modes == [HVACMode.OFF, HVACMode.HEAT]
    assert heating.unique_id == "myuplink_device_40006_thermostat"


@pytest.mark.parametrize(
    "supported, current, expected",
    [
        ("off, on, heat,heat, ", "on", [HVACMode.OFF, HVACMode.HEAT]),
        ("on", "on", []),
        ("", "on", []),
        (None, "on", []),
        (None, "heat", [HVACMode.HEAT]),
        ("unknown", "cool", [HVACMode.COOL]),
        (
            "auto,cool,heatcool",
            "cool",
            [HVACMode.AUTO, HVACMode.COOL, HVACMode.HEAT_COOL],
        ),
    ],
)
def test_zone_modes(
    zone: Zone, supported: str | None, current: str, expected: list[HVACMode]
) -> None:
    """Ignore unknown modes and fall back to a known current mode."""
    zone.raw_data.update(supportedModes=supported, mode=current)
    entity = MyUplinkZoneClimateEntity(MagicMock(), zone.device, zone)
    assert entity.hvac_modes == expected
    if current == "on":
        assert entity.hvac_mode is None


def test_missing_modes_clear_previous_modes(zone: Zone) -> None:
    """A later response without modes must not leave stale choices."""
    zone.raw_data["supportedModes"] = "off,heat"
    entity = MyUplinkZoneClimateEntity(MagicMock(), zone.device, zone)
    zone.raw_data.pop("supportedModes")
    zone.raw_data.pop("mode")
    entity._update_from_zone(zone)
    assert entity.hvac_modes == []
    assert entity.hvac_mode is None
