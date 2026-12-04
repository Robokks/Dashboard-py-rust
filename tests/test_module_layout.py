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
