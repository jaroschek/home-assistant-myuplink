"""Support for myUplink climate entities."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Device, System, Zone
from .const import DOMAIN
from .entity import MyUplinkZoneEntity

# Home Assistant 2026.11 added native_* temperature attributes to climate entities
# and deprecated the old names, which log a warning and stop working in 2027.11.
# Older Home Assistant versions only know the old names.
NATIVE_TEMPERATURE_ATTRS = hasattr(ClimateEntity, "_attr_native_current_temperature")

THERMOSTAT_MODE_MAP: dict[str, HVACMode] = {
    "off": HVACMode.OFF,
    "auto": HVACMode.AUTO,
    "heat": HVACMode.HEAT,
    "cool": HVACMode.COOL,
    "heatcool": HVACMode.HEAT_COOL,
}
THERMOSTAT_MODE_MAP_INVERTED: dict[HVACMode, str] = {
    HVACMode.OFF: "off",
    HVACMode.AUTO: "auto",
    HVACMode.HEAT: "heat",
    HVACMode.COOL: "cool",
    HVACMode.HEAT_COOL: "heatcool",
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the climate platform entities."""

    coordinator = entry.runtime_data
    entities: list[ClimateEntity] = []

    for system in coordinator.data:
        system: System
        for device in system.devices:
            device: Device
            for zone in device.zones:
                zone: Zone
                if not zone.is_command_only:
                    entities.append(
                        MyUplinkZoneClimateEntity(coordinator, device, zone)
                    )

    async_add_entities(entities)


class MyUplinkZoneClimateEntity(MyUplinkZoneEntity, ClimateEntity):
    """Representation a myUplink smart home zone climate entity."""

    def _update_from_zone(self, zone: Zone) -> None:
        """Update attrs from zone."""
        super()._update_from_zone(zone)

        self._attr_name = zone.name
        self._attr_unique_id = f"{DOMAIN}_{self._device.id}_{zone.id}_thermostat"

        self._attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE

        # Some zones report additional modes such as "on" with no HVAC equivalent.
        self._attr_hvac_mode = THERMOSTAT_MODE_MAP.get(zone.mode or "")
        modes: list[HVACMode] = []
        for name in (zone.supported_modes or "").split(","):
            mode = THERMOSTAT_MODE_MAP.get(name.strip())
            if mode is not None and mode not in modes:
                modes.append(mode)
        if not modes and self._attr_hvac_mode is not None:
            modes.append(self._attr_hvac_mode)
        self._attr_hvac_modes = modes

        unit = (
            UnitOfTemperature.CELSIUS
            if zone.is_celsius
            else UnitOfTemperature.FAHRENHEIT
        )
        if NATIVE_TEMPERATURE_ATTRS:
            self._attr_native_current_temperature = zone.temperature
            self._attr_native_temperature_unit = unit
        else:
            self._attr_current_temperature = zone.temperature
            self._attr_temperature_unit = unit

        if (zone.indoor_humidity is not None) and (zone.indoor_humidity != 0):
            self._attr_current_humidity = zone.indoor_humidity
        if zone.setpoint_range_max is not None:
            self._attr_max_temp = zone.setpoint_range_max
        if zone.setpoint_range_min is not None:
            self._attr_min_temp = zone.setpoint_range_min
        if zone.setpoint is not None:
            self._set_target_temperature(zone.setpoint)
        if zone.setpoint_heating is not None and zone.mode in ("heat", "heatcool"):
            self._set_target_temperature(zone.setpoint_heating)
        if zone.setpoint_cooling is not None and zone.mode in ("cool", "heatcool"):
            self._set_target_temperature(zone.setpoint_cooling)

    def _set_target_temperature(self, temperature: float) -> None:
        """Set the target temperature under the name Home Assistant expects."""
        if NATIVE_TEMPERATURE_ATTRS:
            self._attr_native_target_temperature = temperature
        else:
            self._attr_target_temperature = temperature

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        temperature = float(kwargs.get(ATTR_TEMPERATURE))
        if self._zone.mode == "heatcool":
            await self._zone.update_zone_property("setpoint", temperature)
        elif self._zone.mode == "heat":
            await self._zone.update_zone_property("setpointHeat", temperature)
        elif self._zone.mode == "cool":
            await self._zone.update_zone_property("setpointCool", temperature)
        self._set_target_temperature(temperature)
        self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target hvac mode."""
        await self._zone.update_zone_property(
            "mode", THERMOSTAT_MODE_MAP_INVERTED.get(hvac_mode, "heatcool")
        )
        self._attr_hvac_mode = hvac_mode
        self.async_write_ha_state()
