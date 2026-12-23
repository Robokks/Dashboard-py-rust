from desktop.recording.servo_curves import report_curves, FOLDERS

def block(counter, load):
    return f'Counter,{counter}\nNumber of Sampling Data,1\nPosition,Load\n[mm],[N]\n1,{load}\n'

def test_latest_counter_per_side(tmp_path):
    for side, folder in FOLDERS.items():
        path = tmp_path / folder
        path.mkdir()
        n = 2 if side == 'lh' else 3
        (path / '1234_2.csv').write_text(block(n, n*10)+block(1,10))
        (path / '1234_1.csv').write_text(block(99,99))
        (path / '2143_2.csv').write_text(block(99,99))
    result = report_curves({'serial':'1234','repeat_no':2},tmp_path)
    assert result['lh']['points'] == [[1.0,20.0]]
    assert result['rh']['points'] == [[1.0,30.0]]
    assert result['lh']['counter'] == 2
    assert result['rh']['counter'] == 3
    assert not report_curves({'serial':'1234','repeat_no':3},tmp_path)['lh']['points']

def test_ambiguous_latest_counter(tmp_path):
    path = tmp_path / FOLDERS['lh']
    path.mkdir()
    (path / '1234_0.csv').write_text(block(2,10)+block(2,20))
    assert not report_curves({'serial':'1234','repeat_no':0},tmp_path)['lh']['points']
