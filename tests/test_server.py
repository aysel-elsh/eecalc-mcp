import anyio
import pytest
from mcp import Client

from eecalc_mcp.server import mcp

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def call(name, args):
    async with Client(mcp) as client:
        return await client.call_tool(name, args)


async def test_lists_all_tools():
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
    names = {t.name for t in tools}
    assert {
        "pcb_trace_width",
        "pcb_trace_current",
        "pcb_trace_resistance",
        "pcb_microstrip_impedance",
        "nearest_standard_value",
        "list_standard_values",
        "design_voltage_divider",
        "led_series_resistor",
        "rc_filter",
        "lc_resonance",
        "reactance",
        "combine_components",
        "ohms_law",
        "resistor_color_code",
        "linear_regulator_thermal",
        "decibel_convert",
        "buck_converter_design",
    } <= names
    # every tool documents itself and is marked read-only
    for t in tools:
        assert t.description
        assert t.annotations.read_only_hint is True


async def test_trace_width():
    r = await call("pcb_trace_width", {"current_a": 1})
    assert not r.is_error
    assert r.structured_content["width_mil"] == pytest.approx(11.83, abs=0.01)


async def test_si_strings_accepted():
    r = await call("combine_components", {"values": ["4k7", "4.7k"], "how": "parallel"})
    assert r.structured_content["total"] == pytest.approx(2350)


async def test_divider():
    r = await call("design_voltage_divider", {"vin": 5, "vout": 3.3})
    assert abs(r.structured_content["error_pct"]) < 0.5


async def test_led():
    r = await call("led_series_resistor", {"supply_v": 5, "led_forward_v": 2, "led_current_a": "20m"})
    assert r.structured_content["standard_resistor_ohm"] == 150


async def test_rc_pick():
    r = await call("rc_filter", {"target_cutoff_hz": "1k"})
    assert abs(r.structured_content["error_pct"]) < 3


async def test_ohms_law():
    r = await call("ohms_law", {"voltage_v": 12, "resistance_ohm": 6})
    assert r.structured_content["power_w"] == 24


async def test_microstrip_warns_outside_range():
    r = await call("pcb_microstrip_impedance", {"width_mm": 3, "dielectric_height_mm": 0.2})
    assert "warning" in r.structured_content


async def test_bad_input_is_a_clean_tool_error():
    r = await call("led_series_resistor", {"supply_v": 3.3, "led_forward_v": 3.2, "leds_in_series": 2})
    assert r.is_error
    assert "supply" in r.content[0].text

    r = await call("nearest_standard_value", {"value": "banana"})
    assert r.is_error
    assert "parse" in r.content[0].text


async def test_color_code_bands_to_value():
    r = await call("resistor_color_code", {"bands": ["brown", "black", "black", "red", "brown", "red"]})
    assert not r.is_error
    sc = r.structured_content
    assert sc["resistance_ohm"] == 10e3
    assert sc["tolerance_pct"] == 1
    assert sc["tcr_ppm_per_k"] == 50
    assert (sc["min_ohm"], sc["max_ohm"]) == (9900, 10100)


async def test_color_code_value_to_bands():
    r = await call("resistor_color_code", {"value_ohm": "4k7"})
    assert r.structured_content["bands"] == ["yellow", "violet", "red", "gold"]
    r = await call("resistor_color_code", {"value_ohm": "249k", "tolerance_pct": 1})
    assert r.structured_content["bands"] == ["red", "yellow", "white", "orange", "brown"]


async def test_color_code_errors_are_clean():
    r = await call("resistor_color_code", {"value_ohm": "4k75", "band_count": 4})
    assert r.is_error
    r = await call("resistor_color_code", {"bands": ["red", "red"], "value_ohm": 22})
    assert r.is_error


async def test_linear_regulator_thermal():
    r = await call(
        "linear_regulator_thermal",
        {"vin": 5, "vout": "3.3", "load_current_a": "200m", "theta_ja_c_per_w": 180, "ambient_c": 50},
    )
    d = r.structured_content
    assert d["dissipation_w"] == pytest.approx(0.34)
    assert d["junction_temp_c"] == pytest.approx(50 + 0.34 * 180)
    assert d["within_limit"] is True and d["margin_to_tj_max_c"] == pytest.approx(13.8)


async def test_linear_regulator_rejects_vout_above_vin():
    r = await call("linear_regulator_thermal", {"vin": 3.3, "vout": 5, "load_current_a": 0.1})
    assert r.is_error


async def test_decibel_convert():
    r = await call("decibel_convert", {"value": 30, "convert": "dbm_to_watts"})
    assert r.structured_content["result"] == pytest.approx(1.0)


async def test_buck_converter_design():
    # L = 3.3 * 8.7 / (0.3 * 3 * 500k * 12) = 5.317 uH -> 5.6 uH (E12)
    r = await call("buck_converter_design", {"vin": 12, "vout": "3.3", "load_current_a": 3})
    assert not r.is_error
    d = r.structured_content
    assert d["duty_cycle_pct"] == 27.5
    assert d["exact_inductor_h"] == pytest.approx(5.317e-6, rel=1e-3)
    assert d["inductor_h"] == pytest.approx(5.6e-6)
    ripple = 3.3 * 8.7 / (5.6e-6 * 500e3 * 12)
    assert d["ripple_current_a"] == pytest.approx(ripple, rel=1e-4)
    assert d["peak_inductor_current_a"] == pytest.approx(3 + ripple / 2, rel=1e-4)
    assert d["min_output_capacitance_f"] == pytest.approx(ripple / (8 * 500e3 * 0.033), rel=1e-4)


async def test_buck_converter_rejects_step_up():
    r = await call("buck_converter_design", {"vin": 3.3, "vout": 5, "load_current_a": 1})
    assert r.is_error
    assert "below Vin" in r.content[0].text
