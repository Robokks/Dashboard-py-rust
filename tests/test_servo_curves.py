from desktop.recording.servo_curves import report_curves


def csv_block(serial, counter, points, header=True):
    return (f'Workpiece Serial Number,"{serial}"\n' if header else '') + (
        f'Counter,{counter}\nNumber of Sampling Data,{len(points)}\n\n'
        'Position,Load\n[mm],[N]\n' + ''.join(f'{x},{y}\n' for x,y in points) + '\n')


def test_exact_counter_and_serial(tmp_path):
    lh = tmp_path / "LH servo Press"
    rh = tmp_path / "RH servo Press"
    lh.mkdir()
    rh.mkdir()
    (lh / "ABC.csv").write_text(csv_block("ABC", 1, [(1, -5)]) +
                                csv_block("ABC", 2, [(3, 100), (2, 50)], header=False))
    (rh / "ABC(1).csv").write_text(csv_block("ABC", 2, [(10, 20)]))
    result = report_curves({"serial": "ABC", "repeat_no": 2}, tmp_path)
    assert result["lh"]["points"] == [[3, 100], [2, 50]]
    assert result["rh"]["points"] == [[10, 20]]
    assert not report_curves({"serial": "ABC", "repeat_no": 0}, tmp_path)["lh"]["points"]
    (rh / "ABC(1).csv").write_text(csv_block("OTHER", 2, [(10, 20)]))
    assert not report_curves({"serial": "ABC", "repeat_no": 2}, tmp_path)["rh"]["points"]


def test_truncated_and_ambiguous_curves(tmp_path):
    lh = tmp_path / "LH servo Press"
    lh.mkdir()
    path = lh / "ABC.csv"
    path.write_text(csv_block("ABC", 2, [(1, 2)]).replace("Data,1", "Data,2"))
    assert not report_curves({"serial": "ABC", "repeat_no": 2}, tmp_path)["lh"]["points"]
    path.write_text(csv_block("ABC", 2, [(1, 2)]) + csv_block("ABC", 2, [(3, 4)]))
    assert "Multiple" in report_curves({"serial": "ABC", "repeat_no": 2}, tmp_path)["lh"]["status"]
    assert not report_curves({"serial": "../ABC", "repeat_no": 2}, tmp_path)["lh"]["points"]


def test_demo_curves_are_deterministic_and_match_report_endpoints():
    from desktop.recording.servo_curves import demo_curves

    row = {"id": "demo-1", "datalog_received": True,
           "lh_press_position": 125.4, "lh_press_load": 12450,
           "rh_press_position": 125.3, "rh_press_load": 12380}
    curves = demo_curves(row)
    assert curves == demo_curves(row)
    for side in ("lh", "rh"):
        assert len(curves[side]["points"]) == 960
        assert curves[side]["points"][-1] == [row[side + "_press_position"], row[side + "_press_load"]]
        assert curves[side]["points"][0][1] < 0
        assert curves[side]["status"] == "Synthetic demo data"
    assert not demo_curves({**row, "datalog_received": False})["lh"]["points"]
