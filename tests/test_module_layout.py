"""Compatibility paths must resolve to the same module, not duplicate engines."""
import importlib
import pytest

MODULES={
  "analog_acquisition": "plc",
  "digital_acquisition": "plc",
  "io_diagnostics": "plc",
  "plc_blocks": "plc",
  "plc_engineering": "plc",
  "plc_transactions": "plc",
  "real_slmp": "plc",
  "sim_plc": "plc",
  "slmp": "plc",
  "transport": "plc",
  "virtual_slmp": "plc",
  "tag_editor": "plc",
  "tag_workbook": "plc",
  "settings": "configuration",
  "profile": "configuration",
  "display_config": "configuration",
  "download_sources": "configuration",
  "recipe_profiles": "configuration",
  "barcode": "operator",
  "workflow": "operator",
  "fault_catalog": "operator",
  "popup_config": "operator",
  "popup_video": "operator",
  "popup_workbook": "operator",
  "auth": "security",
  "audit": "security",
  "project_lock": "security",
  "probes": "diagnostics",
  "resources": "diagnostics",
  "logging_engine": "recording",
  "logger_journal": "recording",
  "log_recovery": "recording",
  "viewers": "recording",
  "store": "storage"
}

@pytest.mark.parametrize("name,group",MODULES.items())
def test_legacy_import_is_same_implementation(name,group):
    legacy=importlib.import_module("desktop."+name)
    canonical=importlib.import_module("desktop."+group+"."+name)
    assert legacy is canonical


def test_sml_torque_overview_upgrades_restored_profiles_without_reassigning_addresses():
    from desktop.configuration.profile import apply_seal_press_torque_overview
    profile={"id":"seal-press-demo","tags":[{"id":"lh_servo_press_load","label":"Load","unit":"N"},{"id":"rh_servo_press_load","label":"Load","unit":"N"}],
             "overview":["lh_servo_press_load","rh_servo_press_load","cycle_time_ms"],
             "plc_read_blocks":{"telegram":{"fields":[{"name":"lh_servo_press_load","address":"D1660"}]}}}
    before=profile["plc_read_blocks"].copy()
    apply_seal_press_torque_overview(profile)
    apply_seal_press_torque_overview(profile)
    assert profile["overview"]==["T0_LH SERVO TORQUE","T0_RH SERVO TORQUE","cycle_time_ms"]
    assert len(profile["tags"])==4
    assert profile["plc_read_blocks"]==before
    assert profile["tags"][2]["unit"]==""
    assert profile["tags"][0]["id"]=="lh_servo_press_load"
