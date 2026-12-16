from pathlib import Path
import struct
from desktop.app_icons import app_id,icon_path

ROOT=Path(__file__).resolve().parents[1]
KINDS=("dashboard","report_viewer","data_viewer","user_manager","backup","setup","virtual_plc")
def test_application_icon_assets():
    icons=[]
    for kind in KINDS:
        data=icon_path(ROOT,kind).read_bytes()
        reserved,typ,count=struct.unpack_from("<HHH",data)
        assert (reserved,typ)==(0,1)
        sizes=set()
        for i in range(count):
            w,h,_,_,_,_,size,offset=struct.unpack_from("<BBBBHHII",data,6+i*16)
            sizes.add((w or 256,h or 256))
            assert size>0 and offset+size<=len(data)
        assert {(n,n) for n in (16,24,32,48,64,128,256)}<=sizes
        icons.append(data)
    assert len(set(icons))==len(KINDS)
    assert (ROOT/"frontend/icons/virtual_plc.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

def test_packaging_and_taskbar_identity():
    ci=(ROOT/".github/workflows/ci.yml").read_text()
    bat=(ROOT/"Build_EXE.bat").read_text()
    iss=(ROOT/"packaging/dashboard.iss").read_text()
    assert "--icon frontend/icons/dashboard.ico" in ci
    assert '--icon "frontend/icons/$($item.Module).ico"' in ci
    for k in ("ReportViewer report_viewer","DataViewer data_viewer","UserManager user_manager"):
        assert "call :viewer "+k in bat
    assert "SetupIconFile=..\\frontend\\icons\\setup.ico" in iss
    assert 'IconFilename: "{app}\\icons\\backup.ico"' in iss
    for demo in (False,True):
        ids=[app_id(k,demo) for k in KINDS if k!="setup"]
        assert len(set(ids))==len(ids)
    assert app_id("dashboard")!=app_id("dashboard",True)
