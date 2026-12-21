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
