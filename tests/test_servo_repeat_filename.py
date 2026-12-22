from desktop.recording.servo_curves import report_curves, FOLDERS

def test_repeat_filename_ignores_counter(tmp_path):
    for folder in FOLDERS.values():
        path = tmp_path / folder
        path.mkdir()
        for name, load in [('1234_2.csv', 20), ('1234_1.csv', 10), ('2143_2.csv', 99), ('1234.csv', 88)]:
            (path / name).write_text(f'Workpiece Serial Number,other\nCounter,999\nNumber of Sampling Data,1\nPosition,Load\n[mm],[N]\n1,{load}\n')
    for side in report_curves({'serial':'1234','repeat_no':2},tmp_path).values():
        assert side['points'] == [[1.0,20.0]]
    for side in report_curves({'serial':'1234','repeat_no':3},tmp_path).values():
        assert side['points'] == []

def test_ambiguous_sampling_blocks(tmp_path):
    path = tmp_path / FOLDERS['lh']
    path.mkdir()
    block = 'Number of Sampling Data,1\nPosition,Load\n[mm],[N]\n1,{}\n'
    (path / '1234_0.csv').write_text(block.format(10)+block.format(20))
    assert report_curves({'serial':'1234','repeat_no':0},tmp_path)['lh']['points'] == []
