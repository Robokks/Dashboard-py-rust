"""Independent loopback-only applications with explicit, narrow API surfaces."""
import os
import sys
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from desktop.configuration.profile import load_profile
from desktop.configuration import features
from desktop.configuration.data_layout import DataLayout, MARKER
from desktop.security.auth import Accounts
from desktop.security.audit import Audit
from desktop.security.project_lock import ProjectLock
from desktop.security.demo_license import require_valid as require_demo_license, demo_mode
from desktop.storage import open_storage
from desktop.storage.connection import load as load_database
from desktop.recording import viewers, press_reports, report_exports, report_paths, servo_curves

ROOT=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parents[1]))
APPS={
    "user_manager":("User Manager","users","users"),
    "report_viewer":("Report Viewer","reports","reports"),
    "data_viewer":("Data Viewer","logs","logs"),
}

def create_app(kind, native_session=None):
    title,permission,tool=APPS[kind]
    cookie="dynaspede_"+kind
    @asynccontextmanager
    async def lifespan(app):
        require_demo_license(ROOT)
        profile=load_profile(ROOT)
        root=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")))/profile["id"]
        if not root.is_dir():raise RuntimeError("Initialize the project with Dashboard first")
        marker=root/MARKER
        if marker.exists() and marker.read_text(encoding="utf8").strip()!="1":
            raise RuntimeError("Unknown project data layout")
        layout=DataLayout(root,marker.exists())
        if demo_mode(ROOT) and load_database(layout.folder("settings"))["backend"]!="sqlite":raise RuntimeError("Demo edition requires local SQLite")
        if not (layout.folder("security")/"accounts.json").is_file():
            raise RuntimeError("Initialize the project with Dashboard first")
        app.state.layout=layout
        app.state.profile=profile
        app.state.accounts=Accounts(layout.folder("security"),bootstrap=False)
        app.state.audit=Audit(layout.folder("audit"))
        yield
    app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost","testserver"])
    @app.middleware("http")
    async def headers(request,call_next):
        origin=request.headers.get("origin")
        # Native WebEngine POST from about:blank can send Origin: null.
        # Only the one-use capability exchange accepts that opaque origin.
        native_exchange=(native_session is not None and kind in ("report_viewer","data_viewer")
                         and request.method=="POST" and request.url.path=="/api/native-login"
                         and origin=="null")
        if request.method not in ("GET","HEAD","OPTIONS") and origin and origin!=str(request.base_url).rstrip("/") and not native_exchange:
            return JSONResponse({"detail":"Invalid origin"},status_code=403)
        response=await call_next(request)
        response.headers.update({"X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Cache-Control":"no-store"})
        return response
    app.mount("/assets",StaticFiles(directory=ROOT/"frontend"),name="assets")

    def identify(request):
        token=request.cookies.get(cookie)
        user=app.state.accounts.identify(token)
        if not user and native_session is not None:user=native_session.identify(token)
        return user if user and permission in user["permissions"] else None

    def require(request:Request):
        user=identify(request)
        if not user:raise HTTPException(401,"Login required or application access revoked")
        return user

    @app.get("/api/profile")
    def profile():
        return {**app.state.profile,"application_name":title,"bootstrap_password_location":str(app.state.layout.password_file)}

    @app.get("/login")
    def login_page(request:Request):
        if identify(request):return RedirectResponse("/",303)
        return FileResponse(ROOT/"frontend/login.html")

    @app.get("/")
    def index(request:Request):
        return RedirectResponse("/tools/"+tool if identify(request) else "/login",303)

    @app.get("/tools/"+tool)
    def window(request:Request):
        if not identify(request):return RedirectResponse("/login",303)
        return FileResponse(ROOT/"frontend/tools"/(tool+".html"))

    @app.post("/api/login")
    def login(body:dict,response:Response):
        a=app.state.accounts
        token=a.login(body.get("name"),body.get("password"))
        user=a.identify(token)
        if not user or permission not in user["permissions"]:
            if token:a.logout(token)
            raise HTTPException(401,"Invalid credentials or application access denied")
        if native_session is not None:native_session.manual_login()
        app.state.audit.add(user["name"],"login",title)
        response.set_cookie(cookie,token,httponly=True,samesite="strict",max_age=28800)
        return user

    if native_session is not None and kind in ("report_viewer","data_viewer"):
        @app.post("/api/native-login")
        def native_login(request:Request):
            result=native_session.exchange(request.headers.get("X-Native-Login"))
            if not result:return RedirectResponse("/login",303)
            token,user=result
            if permission not in user["permissions"]:
                native_session.sign_out()
                return RedirectResponse("/login",303)
            app.state.audit.add(user["name"],"inherited login",title)
            # Commit a same-origin document before navigating, so Strict
            # cookies work even when the original POST had an opaque origin.
            response=HTMLResponse('<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=/"><title>Opening viewer</title></head><body>Opening viewer… <a href="/">Continue</a></body></html>')
            response.set_cookie(cookie,token,httponly=True,samesite="strict",max_age=28800)
            return response

    @app.get("/api/me")
    def me(user=Depends(require)):return user

    @app.post("/api/logout")
    def logout(request:Request,response:Response):
        app.state.accounts.logout(request.cookies.get(cookie))
        if native_session is not None:native_session.sign_out()
        response.delete_cookie(cookie)
        return {"ok":True}

    if kind=="user_manager":
        @app.get("/api/users")
        def users(user=Depends(require)):return app.state.accounts.list()
        @app.get("/api/audit")
        def audit(user=Depends(require)):return app.state.audit.tail()

        def change(action,body,user):
            # An exclusive project lock prevents account mutations while Dashboard
            # owns a running project, including between idle check and a test start.
            lock=ProjectLock(app.state.layout.root)
            try:lock.acquire()
            except RuntimeError as exc:raise HTTPException(409,"Close Dashboard safely before changing accounts") from exc
            try:
                a=app.state.accounts
                name=body["name"]
                if action=="delete":a.delete(user["name"],name)
                else:getattr(a,action)(user["name"],name,body.get("password",""),body["role"],body["permissions"],body.get("tools"))
                app.state.audit.add(user["name"],"user "+action,name)
                return {"ok":True}
            except (ValueError,KeyError,TypeError) as exc:raise HTTPException(400,str(exc)) from exc
            finally:lock.close()
        @app.post("/api/users")
        def create(body:dict,user=Depends(require)):return change("create",body,user)
        @app.put("/api/users")
        def edit(body:dict,user=Depends(require)):return change("edit",body,user)
        @app.delete("/api/users")
        def delete(body:dict,user=Depends(require)):return change("delete",body,user)

    if kind=="report_viewer":
        @app.get("/api/features")
        def read_features(user=Depends(require)):
            return features.read(app.state.layout.folder("settings"))
        def read(method,*args):
            # Reopen on each request so backend changes are picked up without
            # keeping a stale connection. SQLite handles are thread-local.
            layout=app.state.layout
            cfg=load_database(layout.folder("settings"))
            try:
                with closing(open_storage(layout.folder("database")/"sim.sqlite",cfg["backend"],read_only=True,rollover_mb=cfg["rollover_mb"])) as repo:
                    return getattr(repo,method)(*args)
            except Exception:raise HTTPException(503,"Report database unavailable; check read-only connection") from None
        @app.get("/api/reports")
        def reports(user=Depends(require)):return read("history")
        def query_rows(f,choices=False):
            layout=app.state.layout;cfg=load_database(layout.folder("settings"))
            try:
                with closing(open_storage(layout.folder("database")/"sim.sqlite",cfg["backend"],read_only=True,rollover_mb=cfg["rollover_mb"])) as repo:
                    return press_reports.query_with_choices(repo,f) if choices else press_reports.query(repo,f)
            except ValueError:raise
            except Exception:raise HTTPException(503,"Report database unavailable") from None
        @app.post("/api/reports/query")
        def report_query(a:dict,user=Depends(require)):
            try:
                f=press_reports.filters(a.get("filters",{}))
                if a.get("choices") is True:
                    return press_reports.demo_rows(f,with_choices=True) if a.get("demo") is True else query_rows(f,choices=True)
                rows=press_reports.demo_rows(f) if a.get('demo') is True else query_rows(f)
                return {"rows":rows,"summary":press_reports.summary(rows,f)}
            except ValueError as e:raise HTTPException(400,str(e)) from e
        @app.post("/api/reports/nlp")
        def report_nlp(a:dict,user=Depends(require)):
            if not features.read(app.state.layout.folder("settings"))["nlp_enabled"]:
                raise HTTPException(403,"Report NLP is disabled by the administrator")
            try:return press_reports.interpret(a.get("query"),a.get("previous"))
            except (ValueError,TypeError,AttributeError) as e:raise HTTPException(400,"Invalid report request: "+str(e)) from e
        @app.post("/api/reports/bulk/{fmt}")
        def report_bulk(fmt:str,a:dict,user=Depends(require)):
            if fmt not in ("xlsx","pdf"):raise HTTPException(400,"Unknown export format")
            try:
                f=press_reports.filters(a.get("filters",{}));mode=a.get("mode","reports")
                if mode not in ("reports","summary","spc"):raise ValueError("Invalid report mode")
                rows=press_reports.demo_rows(f) if a.get('demo') is True else query_rows(f)
                if a.get("demo") is True and mode=="reports" and len(rows)==1:
                    rows[0]["servo_curves"]=servo_curves.demo_curves(rows[0])
                if fmt=="pdf" and mode=="reports" and len(rows)>1000:raise ValueError("Narrow PDF export to at most 1000 tests")
                content=(report_exports.export_excel if fmt=="xlsx" else report_exports.export_pdf)(rows,mode,{**f,"demo_data":"SYNTHETIC - NOT FOR PRODUCTION"} if a.get("demo") is True else f)
            except ValueError as e:raise HTTPException(400,str(e)) from e
            return Response(content,media_type="application/pdf" if fmt=="pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f"attachment; filename={report_paths.export_filename(rows,mode,f,fmt,a.get('demo') is True)}"})
        @app.get("/api/reports/{uid}")
        def detail(uid:str,user=Depends(require)):
            data=read("detail",uid)
            if data is None:raise HTTPException(404,"Test not found")
            return {**data,"inspection":press_reports.inspection(data)}
        @app.get("/api/reports/{uid}/servo-curves")
        def individual_servo_curves(uid:str,demo:bool=False,user=Depends(require)):
            if demo:
                curves=servo_curves.demo_report_curves(uid)
                if curves is None:raise HTTPException(404,"Demo report not found")
                return curves
            data=read("detail",uid)
            if data is None:raise HTTPException(404,"Test not found")
            return servo_curves.report_curves(data["general"])
        @app.get("/api/reports/{uid}/export/{fmt}")
        def report_export(uid:str,fmt:str,user=Depends(require)):
            data=detail(uid,user)
            if fmt in ("xlsx","pdf"):
                data["inspection"]["servo_curves"]=servo_curves.report_curves(data["general"])
            if fmt=="xlsx":
                content=report_exports.export_excel([data["inspection"]],"reports",{});mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            elif fmt=="pdf":content=report_exports.export_pdf([data["inspection"]],"reports",{});mime="application/pdf"
            else:raise HTTPException(400,"Unknown export format")
            return Response(content,media_type=mime,headers={"Content-Disposition":f"attachment; filename={report_paths.export_filename([data['inspection']],'reports',{},fmt)}"})

    if kind=="data_viewer":
        @app.get("/api/logs")
        def logs(user=Depends(require)):return viewers.manifests(app.state.layout.folder("logs"))
        @app.get("/api/logs/{ident}")
        def data(ident:str,channels:str="",start:int=0,count:int=1000,user=Depends(require)):
            try:return viewers.tdms_view(app.state.layout.folder("logs"),ident,channels.split(",") if channels else [],start,count)
            except (ValueError,OSError,KeyError) as exc:raise HTTPException(400,"Invalid or unavailable recording") from exc
        @app.get("/api/logs/{ident}/export/{fmt}")
        def export(ident:str,fmt:str,channels:str="",start:int=0,count:int=1000,user=Depends(require)):
            result=data(ident,channels,start,count,user)
            if fmt=="xlsx":content=viewers.excel(result["channels"],result["rows"]);mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            elif fmt=="txt":content="\t".join(result["channels"])+"\n"+"\n".join("\t".join(map(str,row)) for row in result["rows"]);mime="text/plain"
            else:raise HTTPException(400,"Unknown export format")
            return Response(content,media_type=mime,headers={"Content-Disposition":f"attachment; filename=data.{fmt}"})
    return app
