from desktop.logger_journal import RecordingJournal
from desktop.logger_shared.recorder import read_session
from desktop.logger_shared.export_strategies import export_recording
from nptdms import TdmsFile

def test_shared_logger_roundtrip(tmp_path):
    path=tmp_path/"recording.sqlite"
    j=RecordingJournal(path,("speed","torque"),{"test":"sim"})
    j.append([(1700000000.0,100.,5.),(1700000001.0,200.,6.)])
    j.close()
    data=read_session(path)
    assert len(data["samples"])==4
    assert data["metadata"]["test"]=="sim"
    result=export_recording(path,"tdms")
    assert result is not None
    with TdmsFile.open(result) as f:
        assert f["samples"]["speed"][:].tolist()==[100.,200.]
        assert f["timestamps"]["speed"][:].tolist()==[1700000000.,1700000001.]
