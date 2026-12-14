"""In-memory, audience-scoped dashboard delegation and one-use viewer login.

No passwords, shared browser profiles, command-line tokens or session files.
The native transport is restricted to the current OS user.
"""
from threading import RLock
import secrets
import time

VIEWERS={"report_viewer":("reports","reports"),"data_viewer":("logs","logs")}
TOOLS={**VIEWERS,"user_manager":("users","users"),"backup_restore":("backup","backup")}

class DashboardDelegation:
    def __init__(self,accounts):
        self.accounts=accounts
        self.lock=RLock()
        self.parent=None
        self.grants={}

    def login(self,token):
        with self.lock:
            if self.parent!=token:
                self.grants.clear()
                self.parent=token

    def logout(self,token):
        with self.lock:
            if self.parent==token:
                self.parent=None
                self.grants.clear()

    def _user(self,kind):
        required=TOOLS.get(kind)
        user=self.accounts.identify(self.parent) if self.parent else None
        if not required or not user or "view" not in user["permissions"]:return None
        permission,tool=required
        return user if permission in user["permissions"] and tool in user["tools"] else None

    def can_update(self):
        with self.lock:
            user=self.accounts.identify(self.parent) if self.parent else None
            return bool(user and user["role"]=="Admin" and "configure" in user["permissions"])

    def can_launch(self,kind):
        with self.lock:return self._user(kind) is not None

    def handle(self,message):
        op=message.get("op");kind=message.get("kind")
        if not isinstance(kind,str) or kind not in VIEWERS:return {"ok":False}
        with self.lock:
            user=self._user(kind)
            now=time.monotonic()
            self.grants={g:v for g,v in self.grants.items() if v[2]>now and v[1]==self.parent}
            if not user:return {"ok":False}
            if op=="grant":
                if len(self.grants)>=128:return {"ok":False}
                grant=secrets.token_urlsafe(32)
                self.grants[grant]=(kind,self.parent,now+8*3600)
                return {"ok":True,"grant":grant}
            grant=message.get("grant")
            if not isinstance(grant,str) or grant not in self.grants:return {"ok":False}
            record=self.grants[grant]
            if record[0]!=kind or record[1]!=self.parent:return {"ok":False}
            if op=="validate":return {"ok":True,"user":user}
            if op=="revoke":
                self.grants.pop(grant,None)
                return {"ok":True}
            return {"ok":False}

class ViewerDelegation:
    def __init__(self,kind,request):
        self.kind=kind
        self.request=request
        self.lock=RLock()
        self.blocked=False
        self.pending={}
        self.sessions={}

    def _call(self,op,grant=None):
        msg={"op":op,"kind":self.kind}
        if grant is not None:msg["grant"]=grant
        try:return self.request(msg) or {}
        except (RuntimeError,OSError,ValueError):return {}

    def prepare(self):
        """Called by the native launcher only, never by browser navigation."""
        with self.lock:
            if self.kind not in VIEWERS or self.blocked or self.sessions:return None
            self.pending.clear()
        reply=self._call("grant")
        grant=reply.get("grant")
        if not reply.get("ok") or not isinstance(grant,str):return None
        with self.lock:
            if self.blocked or self.sessions:
                self._call("revoke",grant)
                return None
            ticket=secrets.token_urlsafe(32)
            self.pending[ticket]=(grant,time.monotonic()+30)
            return ticket

    def exchange(self,ticket):
        if not isinstance(ticket,str):return None
        with self.lock:
            record=self.pending.pop(ticket,None)
            if self.blocked or not record or record[1]<time.monotonic():return None
        grant=record[0];reply=self._call("validate",grant)
        user=reply.get("user")
        if not reply.get("ok") or not isinstance(user,dict):return None
        with self.lock:
            if self.blocked:return None
            token=secrets.token_urlsafe(32)
            self.sessions[token]=grant
            return token,user

    def identify(self,token):
        with self.lock:grant=self.sessions.get(token)
        if not grant:return None
        reply=self._call("validate",grant)
        user=reply.get("user")
        if not reply.get("ok") or not isinstance(user,dict):
            with self.lock:
                self.sessions.pop(token,None)
                self.blocked=True
            return None
        with self.lock:return user if self.sessions.get(token)==grant else None

    def sign_out(self):
        """Explicit logout is sticky until this viewer process is closed."""
        with self.lock:
            self.blocked=True
            grants=set(self.sessions.values())|{g for g,_ in self.pending.values()}
            self.sessions.clear();self.pending.clear()
        for grant in grants:self._call("revoke",grant)

    def manual_login(self):
        # A deliberately chosen local identity must never be replaced by SSO.
        self.sign_out()
