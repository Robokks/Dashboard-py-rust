"""Native Qt regression: actual report service, fixed scale and wide tables."""
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS","--disable-gpu")
from PySide6.QtCore import QEvent,QPoint,QPointF,Qt,QUrl
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from applications.launch import Window
from applications.service import create_app,ROOT
from desktop.configuration.profile import load_profile
from desktop.security.auth import Accounts
from desktop.storage import open_storage
from qa.standalone_gui import serve

def wait(check,description,seconds=20):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if check():return
        QTest.qWait(50)
    raise AssertionError(description)

def js(view,script):
    result=[]
    view.page().runJavaScript(script,lambda value:result.append(value))
    wait(lambda:bool(result),"Native JS callback missing")
    return result[0]

def scale(view):
    # SetZoomFactor models unexpected native zoom changes, while keyboard
    # and wheel tests deliver events to the real WebEngine focus child.
    for factor in (.25,2.0,1.5):
        view.setZoomFactor(factor)
        QTest.qWait(100)
        assert abs(view.zoomFactor()-1.0)<.001
    target=view.focusProxy() or view
    for key in (Qt.Key.Key_Minus,Qt.Key.Key_Plus,Qt.Key.Key_Equal,Qt.Key.Key_0):
        QTest.keyClick(target,key,Qt.KeyboardModifier.ControlModifier)
        QTest.qWait(80)
        assert abs(view.zoomFactor()-1.0)<.001
    for delta in (-120,120):
        event=QWheelEvent(QPointF(100,100),QPointF(100,100),QPoint(),QPoint(0,delta),Qt.MouseButton.NoButton,Qt.KeyboardModifier.ControlModifier,Qt.ScrollPhase.NoScrollPhase,False)
        QApplication.sendEvent(target,event);QTest.qWait(100)
        assert event.isAccepted() and abs(view.zoomFactor()-1.0)<.001

def main():
    qt=QApplication([])
    out=Path("qa-results");out.mkdir(exist_ok=True)
    evidence=[]
    with TemporaryDirectory() as tmp:
        os.environ.update(DASHBOARD_DATA=tmp,DASHBOARD_PROFILE="seal-press-demo",DASHBOARD_DB_BACKEND="sqlite",DASHBOARD_BOOTSTRAP_PASSWORD="native-scale-password")
        profile=load_profile(ROOT);root=Path(tmp)/profile["id"];root.mkdir()
        Accounts(root)
        db=open_storage(root/"sim.sqlite","sqlite");record=db.register("scale","0001","P","M");db.report("final",record["id"],{"report_sources":{"overall_result":1,"lh_press_load":12450}});db.end(record["id"]);db.close()
        for kind,tool in (("report_viewer","reports"),("data_viewer","logs")):
            with serve(create_app(kind)) as url:
                view=Window(int(url.rsplit(":",1)[1]),kind);view.resize(1280,750);view.show()
                try:
                    view.load(QUrl(url))
                    wait(lambda:js(view,"document.title.endsWith(' — Login') && document.querySelector('#loginHeading')?.textContent.toLowerCase().includes('viewer login')"),"Native login page and module initialization")
                    scale(view)
                    js(view,"document.querySelector('#loginName').value='admin';document.querySelector('#loginPassword').value='native-scale-password';document.querySelector('#loginSubmit').click();true")
                    wait(lambda:view.url().path()=="/tools/"+tool,"Native login did not open viewer: "+kind)
                    wait(lambda:js(view,"document.querySelector('#closeTool')?.textContent==='Sign out'"),"Viewer initialization")
                    scale(view)
                    if kind=="report_viewer":
                        js(view,"document.querySelector('#summaryMode').click();true")
                        wait(lambda:js(view,"!document.querySelector('#summaryPanel').hidden && document.querySelector('#summaryDetailBody tr[data-report-id]')!==null"),"Summary data missing")
                        for width,height in ((1100,700),(1440,900)):
                            view.resize(width,height);QTest.qWait(250)
                            scale(view)
                            metrics=json.loads(js(view,"""JSON.stringify((()=>{const sel=document.querySelector('.report-selection'),content=document.querySelector('.report-content'),scroll=document.querySelector('#detailScroll'),cell=document.querySelector('#summaryDetailBody td');return {viewport:innerWidth,sidebar:sel.getBoundingClientRect().width,content:content.clientWidth,overflow:content.scrollWidth-content.clientWidth,tableOverflow:scroll.scrollWidth-scroll.clientWidth,font:parseFloat(getComputedStyle(cell).fontSize),height:cell.getBoundingClientRect().height}})())"""))
                            assert metrics["sidebar"]>=210 and metrics["font"]>=13 and metrics["height"]>=25,metrics
                            assert metrics["overflow"]<=2 and metrics["tableOverflow"]>0,metrics
                            assert abs(metrics["viewport"]-view.width())<=5,metrics
                            assert js(view,"(()=>{const el=document.querySelector('#detailScroll');el.scrollLeft=el.scrollWidth;return el.scrollLeft>0})()")
                            assert view.grab().save(str(out/("report-desktop-"+str(width)+".png")))
                            evidence.append({"kind":kind,"size":width,"metrics":metrics,"zoom":view.zoomFactor()})
                    else:
                        evidence.append({"kind":kind,"zoom":view.zoomFactor()})
                    view.reload()
                    wait(lambda:view.url().path()=="/tools/"+tool,"Viewer reload")
                    QTest.qWait(300);assert abs(view.zoomFactor()-1.0)<.001
                finally:
                    view.close();view.deleteLater();QTest.qWait(200)
    (out/"native-viewer-scale.json").write_text(json.dumps(evidence,indent=2),encoding="utf8")
    print("NATIVE VIEWER SCALE PASSED",json.dumps(evidence))

if __name__=="__main__":main()
