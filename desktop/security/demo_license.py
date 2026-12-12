"""Offline signed demo entitlement; protected clock state outside project data."""
import base64, hashlib, json, os, re, time
from pathlib import Path
from uuid import uuid4
from .file_mutex import file_mutex

SKEW=2.0
POLICY="demo-license-public.pem"
class LicenseError(RuntimeError): pass

def policy(root):return Path(root)/"config"/POLICY
def demo_mode(root):return policy(root).is_file()
def public_key(path):
    # Normal production editions do not require the optional demo crypto module.
    # Demo editions fail closed with a clear message if it is unavailable.
    try:
        from cryptography.hazmat.primitives.serialization import load_pem_public_key
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise LicenseError("Demo licensing dependency missing. Install desktop/requirements.txt in the Python environment used to launch Dashboard.") from exc
    key=load_pem_public_key(Path(path).read_bytes())
    if not isinstance(key,Ed25519PublicKey):raise LicenseError("Expected Ed25519 public key")
    return key
def encode(data):return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")
def decode(text):
    if not re.fullmatch(r"[A-Za-z0-9_-]+",text):raise ValueError("Invalid encoding")
    return base64.b64decode(text+"="*((-len(text))%4),altchars=b"-_",validate=True)
def signed_key(private,claims):
    raw=json.dumps(claims,sort_keys=True,separators=(",",":")).encode()
    return "D1."+encode(raw)+"."+encode(private.sign(raw))
def verify_key(key,token,device):
    from cryptography.exceptions import InvalidSignature
    try:
        if not isinstance(token,str) or len(token)>4096:raise ValueError()
        version,payload,signature=token.strip().split(".")
        if version!="D1":raise ValueError()
        raw=decode(payload);key.verify(decode(signature),raw);value=json.loads(raw)
        if set(value)!={"edition","device","id","issued_at","expires_at"} or value["edition"]!="demo":raise ValueError()
        if not isinstance(value["id"],str) or not re.fullmatch(r"[a-f0-9]{32}",value["id"]):raise ValueError()
        if any(type(value[x]) is not int for x in ("issued_at","expires_at")) or not 0<value["expires_at"]-value["issued_at"]<=366*86400:raise ValueError()
        if value["device"]!=device:raise LicenseError("Licence belongs to another Windows PC")
        return value
    except LicenseError:raise
    except (InvalidSignature,ValueError,TypeError,KeyError,AttributeError):raise LicenseError("Invalid or modified demo licence key") from None

def machine_id():
    if os.name!="nt":raise LicenseError("Demo licensing requires Windows")
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\Microsoft\Cryptography",0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as handle:
        guid=winreg.QueryValueEx(handle,"MachineGuid")[0]
    return hashlib.sha256(("Dynaspede Dashboard Demo v1:"+str(guid).strip().lower()).encode()).hexdigest()[:32]

def dpapi(data,protect):
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_=[("cbData",wintypes.DWORD),("pbData",ctypes.POINTER(ctypes.c_ubyte))]
    buf=(ctypes.c_ubyte*len(data)).from_buffer_copy(data)
    src=Blob(len(data),ctypes.cast(buf,ctypes.POINTER(ctypes.c_ubyte)));dst=Blob()
    crypt=ctypes.WinDLL("crypt32",use_last_error=True);kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    fn=crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    fn.restype=wintypes.BOOL
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):raise LicenseError("Windows licence state cannot be protected or read")
    try:return ctypes.string_at(dst.pbData,dst.cbData)
    finally:kernel.LocalFree(dst.pbData)

class WindowsState:
    def __init__(self,key):
        if os.name!="nt":raise LicenseError("Demo licensing requires Windows")
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        self.namespace=hashlib.sha256(key.public_bytes(Encoding.Raw,PublicFormat.Raw)).hexdigest()[:32]
        self.folder=Path(os.environ.get("LOCALAPPDATA",str(Path.home()/"AppData"/"Local")))/"Dynaspede"/"DashboardLicensing"
        self.folder.mkdir(parents=True,exist_ok=True)
        self.path=self.folder/(self.namespace+".dpapi")
        self.registry=r"Software\Dynaspede\DashboardLicensing"+"\\"+self.namespace
    def lock(self):return file_mutex(self.folder/(self.namespace+".lock"))
    def load(self):
        import winreg
        disk=self.path.read_bytes() if self.path.exists() else None
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,self.registry) as handle:registry=winreg.QueryValueEx(handle,"State")[0]
        except FileNotFoundError:registry=None
        if disk is None and registry is None:return None
        if disk is None or registry is None:raise LicenseError("Licence state missing; contact licence administrator")
        try:
            values=[json.loads(dpapi(x,False)) for x in (disk,registry)]
            if any(set(v)!={"token","highwater"} or not isinstance(v["token"],str) or type(v["highwater"]) not in (int,float) or not 0<v["highwater"]<253402300799 for v in values):raise ValueError()
            return max(values,key=lambda v:v["highwater"])
        except (ValueError,TypeError,KeyError,LicenseError):raise LicenseError("Licence state invalid or modified") from None
    def save(self,value):
        import winreg
        encrypted=dpapi(json.dumps(value,separators=(",",":")).encode(),True)
        temp=self.path.with_name("."+self.namespace+"."+uuid4().hex+".tmp")
        try:
            with temp.open("xb") as out:out.write(encrypted);out.flush();os.fsync(out.fileno())
            temp.replace(self.path)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,self.registry) as handle:
                winreg.SetValueEx(handle,"State",0,winreg.REG_BINARY,encrypted);winreg.FlushKey(handle)
        finally:temp.unlink(missing_ok=True)

class ClockGuard:
    def __init__(self,key,device,store,wall=time.time,steady=time.monotonic):
        self.key=key;self.device=device;self.store=store;self.wall=wall;self.steady=steady
        self.anchor_wall=None;self.anchor_tick=None
    def check(self,activation=None):
        with self.store.lock():
            old=self.store.load()
            if old is None and activation is None:raise LicenseError("Demo licence activation required")
            token=activation.strip() if activation is not None else old["token"]
            claims=verify_key(self.key,token,self.device);now=self.wall();tick=self.steady()
            if not 0<now<253402300799:raise LicenseError("Invalid Windows system time")
            expected=self.anchor_wall+(tick-self.anchor_tick) if self.anchor_wall is not None else now
            high=max(now,expected,old["highwater"] if old else 0)
            if now+SKEW<high:raise LicenseError("System clock rollback detected. Restore correct UTC time.")
            if now+SKEW<claims["issued_at"]:raise LicenseError("System date is before licence issue time")
            if activation is not None and high>=claims["expires_at"]:
                if old:self.store.save({"token":old["token"],"highwater":high})
                raise LicenseError("Demo licence expired")
            self.store.save({"token":token,"highwater":high})
            self.anchor_wall=high;self.anchor_tick=tick
            if high>=claims["expires_at"]:raise LicenseError("Demo licence expired")
            return claims

def guard(root):
    if not demo_mode(root):return None
    key=public_key(policy(root));return ClockGuard(key,machine_id(),WindowsState(key))
def require_valid(root):
    current=guard(root)
    if current:current.check()
    return current
