"""Warning / error / air flap sensors, the "no room sensor" value and the external temperature option."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_SCAN_INTERVAL
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.open_firenet.const import CONF_EXTERNAL_TEMP_SENSOR, DOMAIN


async def _setup(hass, bridge, options=None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: bridge.host, CONF_SCAN_INTERVAL: 300},
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _entity_id(hass, entry, platform, unique_suffix):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{unique_suffix}")


async def test_warning_error_and_air_flap_sensors(hass, bridge):
    bridge.state["stove"].update({"error_code": 4, "error_sub": 2, "warning_code": 32})
    bridge.state["sensors"].update({"air_flaps_percent": 81.0, "air_flaps_target_percent": 50.0})
    entry = await _setup(hass, bridge)

    def value(key):
        return hass.states.get(_entity_id(hass, entry, "sensor", f"sensor_{key}")).state

    assert value("error_code") == "4"
    assert value("error_sub") == "2"
    assert value("warning_code") == "32"
    assert value("air_flaps_percent") == "81.0"
    assert value("air_flaps_target_percent") == "50.0"


async def test_air_flap_and_warning_sensors_not_created_when_not_reported(hass, bridge):
    entry = await _setup(hass, bridge)  # INITIAL_STATE has no air flaps / warning (older firmware)
    assert _entity_id(hass, entry, "sensor", "sensor_air_flaps_percent") is None
    assert _entity_id(hass, entry, "sensor", "sensor_warning_code") is None
    assert _entity_id(hass, entry, "sensor", "sensor_error_code") is not None


async def test_room_temperature_unavailable_without_room_sensor(hass, bridge):
    bridge.state["sensors"].update({"room_temperature": None, "room_sensor_connected": False})
    entry = await _setup(hass, bridge)
    room = hass.states.get(_entity_id(hass, entry, "sensor", "sensor_room_temperature"))
    climate = hass.states.get(_entity_id(hass, entry, "climate", "climate"))
    assert room.state == "unknown"
    assert climate.attributes.get("current_temperature") is None


async def test_room_temperature_102_4_from_older_firmware_is_ignored(hass, bridge):
    bridge.state["sensors"]["room_temperature"] = 102.4
    entry = await _setup(hass, bridge)
    room = hass.states.get(_entity_id(hass, entry, "sensor", "sensor_room_temperature"))
    assert room.state == "unknown"


async def test_climate_uses_external_temperature_sensor(hass, bridge):
    hass.states.async_set("sensor.living_room", "19.5", {"device_class": "temperature"})
    entry = await _setup(hass, bridge, {CONF_EXTERNAL_TEMP_SENSOR: "sensor.living_room"})
    climate_id = _entity_id(hass, entry, "climate", "climate")
    assert hass.states.get(climate_id).attributes["current_temperature"] == 19.5

    # follows the external sensor right away, without waiting for the next bridge poll
    hass.states.async_set("sensor.living_room", "20.1", {"device_class": "temperature"})
    await hass.async_block_till_done()
    assert hass.states.get(climate_id).attributes["current_temperature"] == 20.1

    # external sensor unavailable -> falls back to the stove's own room temperature
    hass.states.async_set("sensor.living_room", "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(climate_id).attributes["current_temperature"] == 20.0


async def test_options_flow_sets_external_sensor(hass, bridge):
    hass.states.async_set("sensor.living_room", "19.5", {"device_class": "temperature"})
    entry = await _setup(hass, bridge)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_EXTERNAL_TEMP_SENSOR: "sensor.living_room"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_EXTERNAL_TEMP_SENSOR] == "sensor.living_room"
    climate_id = _entity_id(hass, entry, "climate", "climate")
    assert hass.states.get(climate_id).attributes["current_temperature"] == 19.5


async def test_insertion_motor_sensors_from_raw_values_in_the_sensors_card(hass, bridge):
    bridge.state["raw_sensors"] = {"insertionMotor": 226, "insertionCurrent": 21}
    entry = await _setup(hass, bridge)
    registry = er.async_get(hass)
    for key, expected in (("insertion_motor", "226"), ("insertion_motor_current", "21")):
        entity_id = _entity_id(hass, entry, "sensor", f"sensor_{key}")
        assert entity_id is not None
        reg_entry = registry.async_get(entity_id)
        assert reg_entry.disabled_by is None
        assert reg_entry.entity_category is None
    assert hass.states.get(_entity_id(hass, entry, "sensor", "sensor_insertion_motor")).attributes[
        "unit_of_measurement"
    ] == "‰"
    assert "unit_of_measurement" not in hass.states.get(
        _entity_id(hass, entry, "sensor", "sensor_insertion_motor_current")
    ).attributes


async def test_insertion_motor_sensors_not_created_when_not_reported(hass, bridge):
    bridge.state["raw_sensors"] = {}
    entry = await _setup(hass, bridge)
    assert _entity_id(hass, entry, "sensor", "sensor_insertion_motor") is None
    assert _entity_id(hass, entry, "sensor", "sensor_insertion_motor_current") is None


async def test_pellet_level_sensors_when_available(hass, bridge):
    bridge.state["pellet"] = {
        "available": True,
        "level_percent": 29.9,
        "remaining_kg": 13.5,
        "distance_cm": 49.2,
        "raw_distance_mm": 492,
        "low_level": True,
        "error_count": 0,
    }
    entry = await _setup(hass, bridge)

    assert hass.states.get(_entity_id(hass, entry, "sensor", "sensor_pellet_level_percent")).state == "29.9"
    assert hass.states.get(_entity_id(hass, entry, "sensor", "sensor_pellet_remaining_kg")).state == "13.5"
    assert hass.states.get(_entity_id(hass, entry, "sensor", "sensor_pellet_distance_cm")).state == "49.2"
    assert hass.states.get(_entity_id(hass, entry, "binary_sensor", "pellet_low")).state == "on"


async def test_pellet_level_sensors_not_created_when_not_available(hass, bridge):
    entry = await _setup(hass, bridge)
    assert _entity_id(hass, entry, "sensor", "sensor_pellet_level_percent") is None
    assert _entity_id(hass, entry, "sensor", "sensor_pellet_remaining_kg") is None
    assert _entity_id(hass, entry, "sensor", "sensor_pellet_distance_cm") is None
    assert _entity_id(hass, entry, "binary_sensor", "pellet_low") is None


async def test_pellet_empty_binary_sensor_disabled_by_default(hass, bridge):
    bridge.state["stove"]["error_code"] = 0
    entry = await _setup(hass, bridge)
    entity_id = _entity_id(hass, entry, "binary_sensor", "pellet_empty")
    assert entity_id is not None
    reg_entry = er.async_get(hass).async_get(entity_id)
    assert reg_entry is not None
    assert reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(entity_id) is None


async def test_pellet_empty_binary_sensor(hass, bridge):
    bridge.state["stove"]["error_code"] = 0
    entry = await _setup(hass, bridge)
    entity_id = _entity_id(hass, entry, "binary_sensor", "pellet_empty")
    er.async_get(hass).async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "off"


async def test_pellet_empty_binary_sensor_when_error_code_1(hass, bridge):
    bridge.state["stove"]["error_code"] = 1
    bridge.state["pellet"] = {"available": True, "low_level": False}
    entry = await _setup(hass, bridge)
    entity_id = _entity_id(hass, entry, "binary_sensor", "pellet_empty")
    er.async_get(hass).async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "on"
    assert hass.states.get(_entity_id(hass, entry, "binary_sensor", "pellet_low")).state == "off"


async def test_generic_extension_sensors_dynamically_created(hass, bridge):
    bridge.state["extensions"] = {
        "ambient_sensor": {
            "enabled": True,
            "running": True,
            "healthy": True,
            "status": "ok",
            "temperature_c": 22.4,
            "humidity_percent": 55.0,
            "alert": False,
        }
    }
    entry = await _setup(hass, bridge)

    temp_state = hass.states.get(_entity_id(hass, entry, "sensor", "ext_ambient_sensor_temperature_c"))
    assert temp_state is not None
    assert temp_state.state == "22.4"
    assert temp_state.attributes.get("unit_of_measurement") == "°C"
    assert temp_state.attributes.get("device_class") == "temperature"

    hum_state = hass.states.get(_entity_id(hass, entry, "sensor", "ext_ambient_sensor_humidity_percent"))
    assert hum_state is not None
    assert hum_state.state == "55.0"
    assert hum_state.attributes.get("unit_of_measurement") == "%"

    alert_state = hass.states.get(_entity_id(hass, entry, "binary_sensor", "ext_bin_ambient_sensor_alert"))
    assert alert_state is not None
    assert alert_state.state == "off"


async def test_generic_extension_unavailable_when_unhealthy(hass, bridge):
    bridge.state["extensions"] = {
        "faulty_sensor": {
            "enabled": True,
            "running": False,
            "healthy": False,
            "status": "sensor failed",
            "distance_cm": 15.0,
        }
    }
    entry = await _setup(hass, bridge)
    sensor = hass.states.get(_entity_id(hass, entry, "sensor", "ext_faulty_sensor_distance_cm"))
    assert sensor is not None
    assert sensor.state == "unavailable"


async def test_nested_extension_values_and_metadata_inference(hass, bridge):
    bridge.state["extensions"] = {
        "custom_ext": {
            "enabled": True,
            "running": True,
            "healthy": True,
            "fault": False,
            "status": "ok",
            "values": {
                "mode": "auto",
                "fill_level_raw": 512,
                "count_m": 42,
                "items_c": 7,
                "level_percent": 64.5,
                "low": True,
            },
        }
    }
    entry = await _setup(hass, bridge)

    mode_state = hass.states.get(_entity_id(hass, entry, "sensor", "ext_custom_ext_mode"))
    assert mode_state is not None
    assert mode_state.state == "auto"
    assert mode_state.attributes.get("state_class") is None
    assert mode_state.attributes.get("unit_of_measurement") is None

    raw_state = hass.states.get(_entity_id(hass, entry, "sensor", "ext_custom_ext_fill_level_raw"))
    assert raw_state is not None
    assert raw_state.attributes.get("unit_of_measurement") is None

    m_state = hass.states.get(_entity_id(hass, entry, "sensor", "ext_custom_ext_count_m"))
    assert m_state is not None
    assert m_state.attributes.get("unit_of_measurement") is None

    c_state = hass.states.get(_entity_id(hass, entry, "sensor", "ext_custom_ext_items_c"))
    assert c_state is not None
    assert c_state.attributes.get("unit_of_measurement") is None

    pct_state = hass.states.get(_entity_id(hass, entry, "sensor", "ext_custom_ext_level_percent"))
    assert pct_state is not None
    assert pct_state.attributes.get("unit_of_measurement") == "%"

    low_state = hass.states.get(_entity_id(hass, entry, "binary_sensor", "ext_bin_custom_ext_low"))
    assert low_state is not None
    assert low_state.state == "on"


