"""Regression tests for the myUplink water heater temperature attributes."""

from unittest.mock import MagicMock

import pytest
from homeassistant.const import UnitOfTemperature

from custom_components.myuplink.api import Device, Parameter
from custom_components.myuplink.water_heater import MyUplinkWaterHeaterEntity


def test_water_heater_temperatures(caplog: pytest.LogCaptureFixture) -> None:
    """Check readings, target range and scaled limits through Home Assistant."""
    device = Device({"id": "device"}, MagicMock())
    device.parameters = [
        Parameter({"parameterId": "528", "value": 48.5}, device),
        Parameter(
            {
                "parameterId": "527",
                "value": 55,
                "minValue": 2000,
                "maxValue": 6500,
                "scaleValue": "0.01",
            },
            device,
        ),
        Parameter({"parameterId": "516", "value": 5}, device),
        Parameter({"parameterId": "500", "enumValues": [{"text": "Eco"}]}, device),
        Parameter({"parameterId": "406", "strVal": "Eco"}, device),
    ]
    entity = MyUplinkWaterHeaterEntity(MagicMock(), device)
    entity.hass = MagicMock()
    entity.hass.config.units.temperature_unit = UnitOfTemperature.CELSIUS

    assert entity.state_attributes["current_temperature"] == 48.5
    assert entity.state_attributes["temperature"] == 55
    assert entity.state_attributes["target_temp_high"] == 55
    assert entity.state_attributes["target_temp_low"] == 50
    assert entity.capability_attributes["min_temp"] == 20
    assert entity.capability_attributes["max_temp"] == 65
    assert "writes the deprecated" not in caplog.text
