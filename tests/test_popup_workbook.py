"""Popup master imports, media resolution and engineering-only catalog updates."""
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest

from desktop.app import app
from desktop.popup_config import operator_popup, validate_button_binding, validate_popup_bindings
from desktop.popup_workbook import import_popups, template_csv
from desktop.settings import Settings


def workbook(sheets):
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    out = BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


def four_sheets():
    return {
        "Live parameter configuration": [
            ["Popup ID", "Telegram tag", "Alias name", "Unit", "Min", "Max", "Precision"],
            [631, "pressure", "Clamping pressure", "bar", 10, 15, 2],
        ],
        "Text and media configuration": [
            ["Popup ID", "Content type", "Text / File location", "Blink", "Blink interval (ms)",
             "Text colour", "Background colour", "Font size", "Video autoplay", "Video loop", "Audio enable"],
            [631, "Text", "Verify connector position", "Yes", 800, "#123456", "white", 26],
            [631, "Image", "Images/Inspection.png", "No"],
            [631, "Video", "Videos/Assembly.mp4", "No", None, None, None, None, True, True, False],
        ],
        "Button configuration": [
            ["Popup ID", "Button", "PLC write", "Address*", "Type", "Value"],
            [631, "OK", "Yes", "SIM.OK", "Boolean", True],
            [631, "Inspect again", "No"],
        ],
        "Popup configuration": [
            ["Popup ID", "Trigger type", "Trigger value", "Title", "Enable"],
            [631, "Step number", 25, "Connector inspection", "Yes"],
            [632, "Popup ID", 632, "Paused definition", "No"],
        ],
    }


def test_excel_content_and_persistence(tmp_path):
    popups = import_popups(workbook(four_sheets()), "Popup_Master.xlsx")
    popup = popups[0]
    text, image, video = popup["content"]
    assert (popup["trigger"], popup["value"], popup["message"]) == ("step", 25, "Verify connector position")
    assert (text["blink"], text["blink_ms"], text["font_size"], text["color"], text["background"]) == (
        True, 800, 26, "#123456", "white")
    assert (video["autoplay"], video["loop"], video["audio"]) == (True, True, False)
    assert popup["parameters"] == ["pressure"]
    assert popup["parameter_options"]["pressure"] == {
        "alias": "Clamping pressure", "unit": "bar", "min": 10, "max": 15, "precision": 2}
    assert image["path"] == "Images/Inspection.png"
    assert image["url"] == "/api/popup-media/631/1"
    assert operator_popup(popup)["content"][1]["path"] == image["url"]
    assert operator_popup(popup)["content"][1]["filename"] == "Inspection.png"
    assert not popups[1]["enabled"]
    assert popup["buttons"][0]["value"] is True
    assert not popup["buttons"][1]["write_enabled"]
    settings = Settings(tmp_path)
    settings.save({**settings.value, "popups": popups})
    assert Settings(tmp_path).value["popups"] == popups


def test_legacy_biff_workbook():
    fixture = Path(__file__).parent / "fixtures" / "popup-master-legacy.xls"
    loading, inspection = import_popups(fixture.read_bytes(), fixture.name)
    assert loading["message"] == "Load the component"
    assert loading["content"][1]["path"] == "Images/Loading.jpg"
    assert loading["buttons"][0]["type"] == "boolean"
    assert loading["buttons"][0]["value"] is True
    assert "close_on_response" not in loading
    assert [item["type"] for item in inspection["content"]] == ["text"]
    assert inspection["trigger"] == "step"
    assert not inspection["buttons"][0]["write_enabled"]


def test_csv_template_and_flat_record():
    assert import_popups(template_csv(), "Popup_Master.CSV")[0]["buttons"][1]["address"] == "SIM.REJECT"
    csv = ("Popup ID,Trigger type,Trigger value,Title,Message,Button,PLC write,Address,Type,Value\r\n"
           '7,Step,3,Setup,"Check position, then confirm",Set,Yes,SIM.VALUE,Integer,2\r\n')
    popup = import_popups(csv.encode(), "flat.csv")[0]
    assert popup["buttons"][0]["value"] == 2 and popup["message"] == "Check position, then confirm"


def test_documented_compact_headings_and_order():
    sheets = {
        "Popups": [["ID", "TriggerType", "TriggerValue", "Title", "Enabled", "Order"],
                   [1, "Popup ID", 1, "Loading", "Yes", 2], [2, "Step", 7, "Fitting", "Yes", 1]],
        "Content": [["ID", "Order", "Type", "TextOrPath", "Blink", "Interval", "Font", "Color"],
                    [1, None, "Text", "Last"], [2, 2, "Text", "Unrelated row"],
                    [1, 2, "Text", "Tied A"], [1, 1, "Image", "guide.jpg"],
                    [1, 2, "Text", "Tied B", "Yes", 600, 24, "red"], [1, None, "Text", "Unnumbered"]],
        "Parameters": [["ID", "Tag key", "Alias", "Unit", "Limits", "Order"],
                       [1, "speed", "Speed", "rpm", "0..100", 10],
                       [1, "pressure", "Pressure", "bar", "[10, 15]", 2]],
        "Buttons": [["ID", "Label", "Write enabled", "Approved destination tag/address", "Type", "Value", "Order"],
                    [1, "Accept", "Yes", "SIM.OK", "BOOL", True, 1],
                    [1, "Set", "Yes", "decision", "Integer", 2, 0]],
    }
    fitting, loading = import_popups(workbook(sheets), "Popup_Master.xlsx")
    assert (fitting["id"], loading["id"]) == (2, 1)
    assert [item["text"] or item["path"] for item in loading["content"]] == [
        "guide.jpg", "Tied A", "Tied B", "Last", "Unnumbered"]
    assert loading["content"][0]["url"] == "/api/popup-media/1/0"
    assert loading["content"][2]["blink_ms"] == 600 and loading["content"][2]["font_size"] == 24
    assert loading["parameters"] == ["pressure", "speed"]
    assert (loading["parameter_options"]["pressure"]["min"], loading["parameter_options"]["pressure"]["max"]) == (10, 15)
    assert [b["label"] for b in loading["buttons"]] == ["Set", "Accept"]

    row = {"sheet": "PCWrite", "name": "decision", "source": "decision", "address": "D2600",
           "count": 1, "type": "uint16"}
    saved = validate_popup_bindings([loading], [], [row], loading["parameters"])[0]
    button = saved["buttons"][0]
    assert button["address"] == "D2600" and button["destination_tag"] == "decision"
    assert validate_button_binding(button, [], [row]) == row
    with pytest.raises(ValueError, match="changed address"):
        validate_button_binding(button, [], [{**row, "address": "D2601"}])
    with pytest.raises(ValueError, match="permitted PCWrite"):
        validate_popup_bindings([loading], [], [], loading["parameters"])
    with pytest.raises(ValueError, match="permitted PCWrite"):
        validate_popup_bindings([loading], [], [row, {**row, "address": "D2601"}], loading["parameters"])
    with pytest.raises(ValueError, match="ambiguous address"):
        validate_popup_bindings([loading], [], [row, {**row, "name": "other"}], loading["parameters"])


def test_csv_short_content_type_and_invalid_order():
    data = ("Record,ID,TriggerType,TriggerValue,Title,Type,TextOrPath,Order\n"
            "Popup,1,Step,9,Assembly,,,\nContent,1,,,,Text,Second,2\nContent,1,,,,Text,First,1\n").encode()
    items = import_popups(data, "popup.csv")[0]["content"]
    assert [item["text"] for item in items] == ["First", "Second"]
    with pytest.raises(ValueError, match="Order must be a whole number"):
        import_popups(data.replace(b"Second,2", b"Second,1.5"), "popup.csv")


@pytest.mark.parametrize(("sheet", "row", "pattern"), [
    ("Live parameter configuration", [900, "unassigned"], "unknown Popup ID"),
    ("Live parameter configuration", [631, "torque", None, None, 15, 10], "minimum exceeds maximum"),
    ("Popup configuration", [633, "Step", 25, "Repeated"], "Duplicate popup trigger"),
    ("Popup configuration", [631, "Step", 80, "Repeated"], "Duplicate Popup ID"),
    ("Text and media configuration", [631, "Image", r"\\server\photos\a.jpg"], "local media"),
    ("Text and media configuration", [631, "Video", "../elsewhere.mp4"], "local media"),
    ("Text and media configuration", [631, "Image", "private.json"], "extension"),
    ("Text and media configuration", [631, "Text", "=A1"], "formula"),
    ("Button configuration", [631, "Set", "Yes", "SIM.OK", "BOOL", "maybe"], "Boolean"),
    ("Button configuration", [631, "Set", "Yes", "D1000", "uint16", 65536], "between"),
])
def test_reject_invalid_definitions(sheet, row, pattern):
    sheets = four_sheets()
    sheets[sheet].append(row)
    with pytest.raises(ValueError, match=pattern):
        import_popups(workbook(sheets), "Popup_Master.xlsx")


def test_validate_bindings():
    fields = [{"sheet": "Telegram", "name": "pressure", "count": 1}]
    popup = import_popups(workbook(four_sheets()), "master.xlsx")[0]
    validate_popup_bindings([popup], [], fields)
    with pytest.raises(ValueError, match="unknown live telegram tag"):
        validate_popup_bindings([popup], [], [])
    fields = [{"sheet": "PCWrite", "name": "decision", "source": "decision", "address": "D2600",
               "count": 1, "type": "uint16"}]
    button = {"write_enabled": True, "type": "integer", "address": "D2600", "value": 42}
    assert validate_button_binding(button, [], fields) is fields[0]
    with pytest.raises(ValueError, match="range"):
        validate_button_binding({**button, "value": -1}, [], fields)
    with pytest.raises(ValueError, match="permitted"):
        validate_button_binding({**button, "address": "D2500"}, [], fields)
    with pytest.raises(ValueError, match="permitted"):
        validate_button_binding(button, [], [{**fields[0], "source": "pc_ack"}])
    with pytest.raises(ValueError, match="type does not match"):
        validate_button_binding({**button, "type": "boolean", "value": True}, [], fields)


def test_popup_master_api(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_DATA", str(tmp_path))
    monkeypatch.setenv("DASHBOARD_AUTO_COMMANDS", "0")
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD", "popup-api-test-secret")
    with TestClient(app) as client:
        def login(name, password):
            assert client.post("/api/login", json={"name": name, "password": password}).status_code == 200
        def upload(data, filename="Popup_Master.xlsx"):
            return client.post("/api/popup-config/import", params={"filename": filename}, content=data)

        assert client.get("/api/popup-config").status_code == 401
        login("admin", "popup-api-test-secret")
        assert client.put("/api/operators",json={"operators":[{"id":"QA01","name":"QA Operator"}]}).status_code == 200
        assert client.get("/api/popup-config/capabilities").json()=={"save_method":"POST","save_path":"/api/popup-config/save","revision":2}
        stale_settings = client.get("/api/settings").json()
        assert (client.get("/api/popup-config/template").content == template_csv()
                and client.get("/tools/popups").status_code == 200)
        master = workbook(four_sheets())
        response = upload(master)
        assert response.status_code == 200, response.text
        imported = response.json()
        exported=client.get("/api/popup-config/export")
        assert exported.status_code==200
        assert import_popups(exported.content,"master.csv")==import_popups(master,"master.xlsx")
        changed={**imported["popups"][0],"title":"Edited instruction"}
        edited=client.post("/api/popup-config/save",json={"popups":[changed],"previous":imported["popups"]})
        assert edited.status_code==200,edited.text
        assert edited.json()["popups"][0]["title"]=="Edited instruction"
        assert client.post("/api/popup-config/save",json={"popups":imported["popups"],"previous":imported["popups"]}).status_code==409
        assert client.post("/api/popup-config/save",json={"popups":imported["popups"],"previous":edited.json()["popups"]}).status_code==200
        # Round-trip a newly created instruction through the exact editor payload.
        import json
        new_popup={"id":900,"trigger":"popup_id","value":900,"title":"New instruction",
                   "enabled":True,"popup_type":"information","width_px":720,"height_px":480,"content":[{"type":"text",
                   "text":"Verify mounting","blink":True,"blink_ms":750,"font_size":32,
                    "text_align":"center","vertical_align":"bottom",
                   "color":"red","background":"#ffffff","blink_background":"#ffe3a3"}],"parameters":[],"parameter_options":{},"buttons":[]}
        created=client.post("/api/popup-config/save",json={"popups":imported["popups"]+[new_popup],"previous":imported["popups"]})
        assert created.status_code==200,created.text
        persisted=json.loads(app.state.runtime.settings.path.read_text(encoding="utf8"))
        assert persisted["popups"]==created.json()["popups"]
        assert (persisted["popups"][-1]["width_px"], persisted["popups"][-1]["height_px"]) == (720, 480)
        assert persisted["popups"][-1]["content"][0]["blink"] is True
        assert persisted["popups"][-1]["content"][0]["text_align"] == "center"
        assert persisted["popups"][-1]["content"][0]["vertical_align"] == "bottom"
        assert persisted["popups"][-1]["content"][0]["blink_ms"]==750
        assert persisted["popups"][-1]["content"][0]["blink_background"]=="#ffe3a3"
        from desktop.popup_workbook import export_popups
        assert import_popups(export_popups(created.json()["popups"]), "master.csv")[-1]["content"][0]["blink_background"]=="#ffe3a3"
        invalid={**new_popup,"parameters":["not_a_mapped_tag"]}
        rejected=client.post("/api/popup-config/save",json={"popups":imported["popups"]+[invalid],"previous":created.json()["popups"]})
        assert rejected.status_code==400 and "not_a_mapped_tag" in rejected.text
        assert client.get("/api/popup-config").json()==created.json()
        assert client.post("/api/popup-config/save",json={"popups":imported["popups"],"previous":created.json()["popups"]}).status_code==200
        media = imported["popups"][0]["content"][1]["url"]
        assert client.get(media).status_code == 404
        path = app.state.runtime.data / "Images" / "Inspection.png"
        path.parent.mkdir()
        path.write_bytes(b"configured image content")
        assert client.get(media).content == path.read_bytes()
        preview=client.get("/api/popup-config/preview-media",params={"kind":"image","path":"Images/Inspection.png"})
        assert preview.status_code==200 and preview.content==path.read_bytes()
        assert client.get("/api/popup-config/preview-media",params={"kind":"image","path":"../secret.png"}).status_code==404
        assert client.get("/api/popup-config/preview-media",params={"kind":"video","path":"Images/Inspection.png"}).status_code==404
        video = imported["popups"][0]["content"][2]["url"]
        clip = app.state.runtime.data / "Videos" / "Assembly.mp4"
        clip.parent.mkdir()
        clip.write_bytes(bytes(range(64)))
        seek = client.get(video, headers={"Range": "bytes=16-31"})
        assert seek.status_code == 206 and seek.content == bytes(range(16, 32))
        assert client.get("/api/popup-media/631/-1").status_code == 404
        assert client.get("/api/popup-media/631/0").status_code == 404
        failed = four_sheets()
        failed["Live parameter configuration"][1][1] = "unmapped_sensor"
        response = upload(workbook(failed))
        assert response.status_code == 400 and "unmapped_sensor" in response.text
        assert client.get("/api/popup-config").json() == imported

        stale_settings["regular"]["interval_ms"] = 240
        settings = client.put("/api/settings", json=stale_settings)
        assert settings.status_code == 200 and settings.json()["regular"]["interval_ms"] == 240
        assert settings.json()["popups"] == imported["popups"]
        assert client.post("/api/sim", json={"action": "start"}).status_code == 200
        assert upload(master).status_code == 409
        assert client.post("/api/popup-config/save",json={"popups":[],"previous":imported["popups"]}).status_code==409
        assert client.get("/api/popup-config").json() == imported
        assert client.post("/api/sim", json={"action": "stop"}).status_code == 200
        assert client.post("/api/users", json={"name": "viewer", "password": "viewer-popup-test",
                           "role": "Operator", "permissions": ["view"]}).status_code == 200
        client.post("/api/logout")
        assert client.get(media).status_code == 401
        login("viewer", "viewer-popup-test")
        assert client.get(media).status_code == 401
        assert client.post("/api/operator-selection",json={"id":"QA01"}).status_code == 200
        assert client.get(media).status_code == 200
        assert upload(master).status_code == 403
        assert client.post("/api/popup-config/save",json={"popups":[],"previous":[]}).status_code==403
        assert client.get("/api/popup-config/export").status_code==403
        assert client.get("/api/popup-config/capabilities").status_code==403
        assert client.get("/tools/popups").status_code == 403
        assert client.get("/api/popup-config/template").status_code == 403
        assert client.get("/api/popup-config").status_code == 403
        assert client.get("/api/popup-config/preview-media",params={"kind":"image","path":"Images/Inspection.png"}).status_code==403

def test_popup_export_round_trip():
    from desktop.popup_workbook import export_popups
    popups=import_popups(template_csv(),"master.csv")
    popups[0]["buttons"][0]["display_label"]="Confirm"
    assert import_popups(export_popups(popups),"master.csv")==popups


def test_popup_dimensions_are_optional_validated_and_round_trip():
    from desktop.popup_config import normalize_popups, operator_popup
    from desktop.popup_workbook import export_popups
    original = import_popups(template_csv(), "master.csv")[0]
    assert original["width_px"] is None and original["height_px"] is None
    sized = normalize_popups([{**original, "width_px": 720, "height_px": 480}])
    assert import_popups(export_popups(sized), "master.csv") == sized
    assert operator_popup(sized[0])["width_px"] == 720
    assert operator_popup(sized[0])["height_px"] == 480
    assert normalize_popups([{**original, "width_px": "", "height_px": 300}])[0]["width_px"] is None
    for key, value in (("width_px", 319), ("width_px", 3841), ("height_px", 299),
                       ("height_px", 2161), ("width_px", 640.5), ("height_px", "bad")):
        with pytest.raises(ValueError, match="Popup (width|height)"):
            normalize_popups([{**original, key: value}])


def test_popup_text_alignment_defaults_validation_and_csv_round_trip():
    from desktop.popup_config import normalize_popups, operator_popup
    from desktop.popup_workbook import export_popups
    popup = import_popups(template_csv(), "master.csv")[0]
    block = popup["content"][0]
    assert (block["text_align"], block["vertical_align"]) == ("left", "top")
    for horizontal in ("left", "center", "right"):
        for vertical in ("top", "center", "bottom"):
            sized = normalize_popups([{**popup, "content": [{**block, "text_align": horizontal, "vertical_align": vertical}]}])
            assert import_popups(export_popups(sized), "master.csv") == sized
            rendered = operator_popup(sized[0])["content"][0]
            assert (rendered["text_align"], rendered["vertical_align"]) == (horizontal, vertical)
    for key, value in (("text_align", "invalid"), ("vertical_align", "invalid")):
        with pytest.raises(ValueError, match="[Aa]lignment"):
            normalize_popups([{**popup, "content": [{**block, key: value}]}])
