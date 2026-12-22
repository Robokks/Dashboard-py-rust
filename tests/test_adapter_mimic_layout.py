import pytest
from desktop.configuration.model_catalog import ModelCatalog, DEFAULT, revision

def test_display_order_independent_of_plc_master(tmp_path):
    catalog = ModelCatalog(tmp_path)
    names = ["A", "B", "C", "D", "E", "F"]
    bits = [True, False, True, False, False, False]
    model = dict(name="Test", model_no=1, pattern="T", match_mode="master",
                 programs=[dict(label="Test1", value=1)], preferred="Test1", adapter_selection=bits)
    original = catalog.save({**DEFAULT, "models":[model], "adapter_names":names})
    raw = catalog.path.read_bytes()
    assert catalog.display_order() == names
    order = ["F", "B", "C", "D", "E", "A"]
    catalog.save_display_order(names, order)
    assert ModelCatalog(tmp_path).display_order() == order
    assert catalog.path.read_bytes() == raw
    assert catalog.read()["adapter_names"] == names
    assert catalog.read()["models"][0]["adapter_selection"] == bits
    assert revision(catalog.read()) == revision(original)
    with pytest.raises(ValueError):
        catalog.save_display_order(names, ["A"] * 6)
    with pytest.raises(ValueError):
        catalog.save_display_order(names[::-1], order)
    assert catalog.display_order() == order
    catalog.import_adapters(revision(original), ["X", "B", "C", "D", "E", "F"])
    assert catalog.display_order() == ["X", "B", "C", "D", "E", "F"]
