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

PERMISSIONS = {"view","simulate","reports","logs","configure","users","backup"}
ROLE_DEFAULTS = {"Admin":PERMISSIONS,"Supervisor":{"view","simulate","reports","logs","configure"},"Operator":{"view","simulate","reports","logs"}}

def digest(password,salt):
    return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()

def synchronized(method):
    @wraps(method)
    def wrapper(self,*args,**kwargs):
        with self.lock:return method(self,*args,**kwargs)
    return wrapper

class Accounts:
    def __init__(self,root):
        self.lock=RLock()
        self.path=Path(root)/"accounts.json"
        self.sessions={}
        self.failures={}
        self.users=json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else {}
        if not self.users:
            password=os.getenv("DASHBOARD_BOOTSTRAP_PASSWORD") or secrets.token_urlsafe(18)
            self.put("admin",password,"Admin",sorted(PERMISSIONS))
            if not os.getenv("DASHBOARD_BOOTSTRAP_PASSWORD"):
                p=Path(root)/"initial-admin-password.txt"
                fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,"w",encoding="utf8") as f:f.write(password+"\n")
    @synchronized
    def save(self):
        temp=self.path.with_suffix(".tmp")
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,"w",encoding="utf8") as f:json.dump(self.users,f)
        temp.replace(self.path)
    @synchronized
    def put(self,name,password,role,permissions):
        if not isinstance(name,str) or not name.strip() or len(name)>64 or role not in ROLE_DEFAULTS or not set(permissions)<=PERMISSIONS:
            raise ValueError("Invalid account")
        if name=="admin" and (role!="Admin" or set(permissions)!=PERMISSIONS):
            raise ValueError("Bootstrap administrator must retain access")
        if not isinstance(password,str) or not 12<=len(password)<=256:
            raise ValueError("Password must contain 12 to 256 characters")
        salt=secrets.token_hex(16)
        old=self.users.get(name)
        self.users[name]={"salt":salt,"hash":digest(password,salt),"role":role,"permissions":sorted(set(permissions))}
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

    @synchronized
    def create(self,actor,name,password,role,permissions):
        if not isinstance(name,str) or not name.strip() or name!=name.strip() or len(name)>64 or any(ord(c)<32 for c in name):
            raise ValueError("Enter a valid user name (1–64 characters)")
        if name.casefold() in {n.casefold() for n in self.users}:
            raise ValueError("User name already exists or is reserved in history")
        self._check_management(actor,name,role,permissions)
        self.put(name,password,role,permissions)

    @synchronized
    def edit(self,actor,name,password,role,permissions):
        target=self.users.get(name)
        if not target or target.get("deleted"):
            raise ValueError("User not found")
        self._check_management(actor,name,role,permissions)
        if role not in ROLE_DEFAULTS or not isinstance(permissions,list) or not set(permissions)<=PERMISSIONS:
            raise ValueError("Invalid account permissions")
        if password:
            self.put(name,password,role,permissions)
        else:
            old=target.copy()
            self.users[name]={**target,"role":role,"permissions":sorted(set(permissions))}
            try:self.save()
            except Exception:
                self.users[name]=old
                raise
            self.sessions={k:v for k,v in self.sessions.items() if v[0]!=name}

    @synchronized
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
        self.sessions[token]=(name,current+8*3600)
        return token
    @synchronized
    def identify(self,token):
        session=self.sessions.get(token)
        if not session or session[1]<time.monotonic():
            return None
        name=session[0]
        user=self.users.get(name)
        if not user or user.get("deleted"):return None
        return {"name":name,"role":user["role"],"permissions":user["permissions"]}
    @synchronized
    def logout(self,token):
        self.sessions.pop(token,None)
    @synchronized
    def list(self):
        return [{"name":n,"role":v["role"],"permissions":v["permissions"]} for n,v in self.users.items() if not v.get("deleted")]
