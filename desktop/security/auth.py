"""Local simulator accounts. Passwords are salted scrypt hashes; sessions are memory-only."""
import hashlib
import hmac
import json
import os
import secrets
import time
from threading import RLock
from functools import wraps
from pathlib import Path
from .file_mutex import file_mutex

PERMISSIONS = {"view","simulate","reports","logs","configure","users","backup"}
ROLE_DEFAULTS = {"Admin":PERMISSIONS,"Supervisor":{"view","simulate","reports","logs","configure"},"Operator":{"view","simulate","reports","logs"}}

# Visibility is a separate, narrower setting; never grants functional permissions.
TOOL_PERMISSIONS={"models":"view","settings":"configure","shifts":"configure","barcode":"configure","profiles":"configure","profile":"configure",
                  "popups":"configure","download":"configure","fault":"view","tags":"configure",
                  "diag":"view","io":"view","reports":"reports","logs":"logs","users":"users","sim":"simulate","sequence_ids":"configure","backup":"backup"}
ROLE_TOOLS={"Admin":set(TOOL_PERMISSIONS),
            "Supervisor":set(TOOL_PERMISSIONS)-{"users","backup"},
            "Operator":{"fault","reports","logs","models"}}

def eligible_tools(permissions):
    permissions=set(permissions)
    return {tool for tool,permission in TOOL_PERMISSIONS.items()
            if permission in permissions and (tool!="sim" or "configure" in permissions)}

def visible_tools(user):
    allowed=eligible_tools(user["permissions"])
    chosen=user.get("tools")
    visible=allowed & (ROLE_TOOLS[user["role"]] if chosen is None else set(chosen))
    # TEMPORARY deployment override: expose model configuration to every viewer.
    if "view" in user["permissions"]:visible.add("models")
    return sorted(visible)

def validate_tools(role,permissions,tools):
    if tools is None:return None
    if not isinstance(tools,list) or any(not isinstance(t,str) for t in tools) or len(tools)!=len(set(tools)) or not set(tools)<=eligible_tools(permissions):
        raise ValueError("Invalid toolbar icons or missing functional permission")
    return sorted(tools)

def digest(password,salt):
    return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()

def synchronized(method):
    @wraps(method)
    def wrapper(self,*args,**kwargs):
        with self.lock:
            if not self._depth:
                self._refresh()
            return method(self,*args,**kwargs)
    return wrapper

def mutating(method):
    @wraps(method)
    def wrapper(self,*args,**kwargs):
        with self.lock:
            if self._depth:return method(self,*args,**kwargs)
            with file_mutex(self.path.with_suffix(".lock")):
                self._depth+=1
                try:
                    self._refresh(force=True)
                    return method(self,*args,**kwargs)
                finally:self._depth-=1
    return wrapper

def fingerprint(user):
    return hashlib.sha256(json.dumps(user,sort_keys=True,separators=(",",":")).encode()).hexdigest()

class Accounts:
    def __init__(self,root,*,bootstrap=True):
        self.lock=RLock()
        self.path=Path(root)/"accounts.json"
        self.sessions={}
        self.failures={}
        self.users={};self._signature=None;self._depth=0
        with file_mutex(self.path.with_suffix(".lock")):
            self._depth=1
            try:
                self._refresh(force=True)
                if not self.path.exists():
                    if not bootstrap:raise ValueError("Initialize the project with Dashboard first")
                    password=os.getenv("DASHBOARD_BOOTSTRAP_PASSWORD") or secrets.token_urlsafe(18)
                    self.put("admin",password,"Admin",sorted(PERMISSIONS))
                    if not os.getenv("DASHBOARD_BOOTSTRAP_PASSWORD"):
                        p=Path(root)/"initial-admin-password.txt"
                        fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                        with os.fdopen(fd,"w",encoding="utf8") as f:f.write(password+"\n")
                elif not self.users or "admin" not in self.users:
                    raise ValueError("Invalid account store; restore an authorized backup")
            finally:self._depth=0

    def _refresh(self,force=False):
        try:
            st=self.path.stat()
            signature=(st.st_mtime_ns,st.st_size,st.st_ino)
        except FileNotFoundError:
            self.users={};self._signature=None;self.sessions.clear()
            return
        if force or signature!=self._signature:
            # File replacement is atomic. Windows may briefly deny access during replacement.
            for attempt in range(3):
                try:
                    data=json.loads(self.path.read_text(encoding="utf8"))
                    if not isinstance(data,dict):raise ValueError("Invalid account store")
                    self.users=data
                    self._signature=signature
                    break
                except PermissionError:
                    if attempt==2:raise
                    time.sleep(.01)

    @mutating
    def save(self):
        temp=self.path.with_suffix(".tmp")
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,"w",encoding="utf8") as f:json.dump(self.users,f)
        temp.replace(self.path)
        self._signature=None
    @mutating
    def put(self,name,password,role,permissions,tools=None):
        if not isinstance(name,str) or not name.strip() or len(name)>64 or role not in ROLE_DEFAULTS or not set(permissions)<=PERMISSIONS:
            raise ValueError("Invalid account")
        if name=="admin" and (role!="Admin" or set(permissions)!=PERMISSIONS):
            raise ValueError("Bootstrap administrator must retain access")
        tools=validate_tools(role,permissions,tools)
        if name=="admin" and tools is not None and set(tools)!=set(TOOL_PERMISSIONS):
            raise ValueError("Bootstrap administrator must retain all toolbar icons")
        if not isinstance(password,str) or not 3<=len(password)<=256:
            raise ValueError("Password must contain 3 to 256 characters")
        salt=secrets.token_hex(16)
        old=self.users.get(name)
        self.users[name]={"salt":salt,"hash":digest(password,salt),"role":role,"permissions":sorted(set(permissions)),"revision":secrets.token_hex(16)}
        if tools is not None:self.users[name]["tools"]=tools
        try:self.save()
        except Exception:
            if old is None:self.users.pop(name,None)
            else:self.users[name]=old
            raise
        self.sessions={k:v for k,v in self.sessions.items() if v[0]!=name}
    def _check_management(self, actor, name, role=None, permissions=None):
        manager=self.users.get(actor)
        if not manager or manager.get("deleted") or "users" not in manager["permissions"]:
            raise ValueError("User management permission required")
        target=self.users.get(name)
        if actor==name:
            raise ValueError("Cannot change or delete the signed-in account")
        if name=="admin":
            raise ValueError("Bootstrap administrator is protected")
        if manager["role"]!="Admin":
            if (target and (target["role"]=="Admin" or not set(target["permissions"])<=set(manager["permissions"]))) or role=="Admin" or (permissions is not None and not set(permissions)<=set(manager["permissions"])):
                raise ValueError("Cannot manage accounts with higher authority")

    @mutating
    def create(self,actor,name,password,role,permissions,tools=None):
        if not isinstance(name,str) or not name.strip() or name!=name.strip() or len(name)>64 or any(ord(c)<32 for c in name):
            raise ValueError("Enter a valid user name (1–64 characters)")
        if name.casefold() in {n.casefold() for n in self.users}:
            raise ValueError("User name already exists or is reserved in history")
        self._check_management(actor,name,role,permissions)
        tools=self._check_tools(actor,role,permissions,tools)
        self.put(name,password,role,permissions,tools)

    def _check_tools(self,actor,role,permissions,tools):
        chosen=validate_tools(role,permissions,tools)
        manager=self.users[actor]
        effective=visible_tools({"role":role,"permissions":permissions,"tools":chosen})
        if manager["role"]!="Admin" and not set(effective)<=set(visible_tools(manager)):
            raise ValueError("Cannot grant toolbar icons beyond your own access")
        return chosen

    @mutating
    def edit(self,actor,name,password,role,permissions,tools=None):
        target=self.users.get(name)
        if not target or target.get("deleted"):
            raise ValueError("User not found")
        self._check_management(actor,name,role,permissions)
        if role not in ROLE_DEFAULTS or not isinstance(permissions,list) or not set(permissions)<=PERMISSIONS:
            raise ValueError("Invalid account permissions")
        if tools is None and role==target["role"] and "tools" in target:
            tools=sorted(set(target["tools"]) & eligible_tools(permissions))
        tools=self._check_tools(actor,role,permissions,tools)
        if password:
            self.put(name,password,role,permissions,tools)
        else:
            old=target.copy()
            self.users[name]={**target,"role":role,"permissions":sorted(set(permissions)),"revision":secrets.token_hex(16)}
            self.users[name].pop("tools",None)
            if tools is not None:self.users[name]["tools"]=tools
            try:self.save()
            except Exception:
                self.users[name]=old
                raise
            self.sessions={k:v for k,v in self.sessions.items() if v[0]!=name}

    @mutating
    def delete(self,actor,name):
        target=self.users.get(name)
        if not target or target.get("deleted"):
            raise ValueError("User not found")
        self._check_management(actor,name)
        # Preserve the historical identity, but revoke credentials and sessions.
        self.users[name]={"role":target["role"],"permissions":[],"deleted":True}
        try:self.save()
        except Exception:
            self.users[name]=target
            raise
        self.sessions={k:v for k,v in self.sessions.items() if v[0]!=name}

    @synchronized
    def login(self,name,password):
        if not isinstance(name,str) or not isinstance(password,str) or len(password)>256 or len(name)>64:
            return None
        current=time.monotonic()
        self.failures={k:v for k,v in self.failures.items() if current-v[1]<60}
        count,_=self.failures.get(name,(0,current))
        if count>=5 or len(self.failures)>1000:
            return None
        user=self.users.get(name)
        if user and user.get("deleted"):user=None
        valid=hmac.compare_digest(digest(password,user["salt"] if user else "00"*16),user["hash"] if user else "00"*64)
        if not user or not valid:
            self.failures[name]=(count+1,current)
            return None
        self.failures.pop(name,None)
        self.sessions={k:v for k,v in self.sessions.items() if v[1]>current}
        if len(self.sessions)>=1024:return None
        token=secrets.token_urlsafe(32)
        self.sessions[token]=(name,current+8*3600,fingerprint(user))
        return token
    @synchronized
    def identify(self,token):
        session=self.sessions.get(token)
        if not session or session[1]<time.monotonic():
            return None
        name=session[0]
        user=self.users.get(name)
        if not user or user.get("deleted") or session[2]!=fingerprint(user):
            self.sessions.pop(token,None)
            return None
        return {"name":name,"role":user["role"],"permissions":user["permissions"],"tools":visible_tools(user)}
    @synchronized
    def logout(self,token):
        self.sessions.pop(token,None)
    @synchronized
    def list(self):
        return [{"name":n,"role":v["role"],"permissions":v["permissions"],"tools":visible_tools(v)} for n,v in self.users.items() if not v.get("deleted")]
