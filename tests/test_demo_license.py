from contextlib import nullcontext
from copy import deepcopy
from uuid import uuid4
import os
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from desktop.security.demo_license import ClockGuard, LicenseError, signed_key, verify_key, dpapi, WindowsState
class MemoryState:
    def __init__(self):self.value=None
    def lock(self):return nullcontext()
    def load(self):return deepcopy(self.value)
    def save(self,value):self.value=deepcopy(value)
def test_signature_device_expiry_and_clock_rollback():
    private=Ed25519PrivateKey.generate();key=private.public_key()
    device="a"*32;clock=[1000000.,100.];store=MemoryState()
    def new():return ClockGuard(key,device,store,lambda:clock[0],lambda:clock[1])
    claims={"edition":"demo","device":device,"id":uuid4().hex,"issued_at":999990,"expires_at":1000100}
    token=signed_key(private,claims)
    with pytest.raises(LicenseError,match="activation"):new().check()
    with pytest.raises(LicenseError,match="another"):verify_key(key,token,"b"*32)
    pieces=token.split(".");sig=pieces[-1];pieces[-1]=("A" if sig[0]!="A" else "B")+sig[1:]
    with pytest.raises(LicenseError):new().check(".".join(pieces))
    g=new();assert g.check(token)==claims
    clock[:]=[1000050.,150.];g.check()
    clock[:]=[1000010.,151.]
    with pytest.raises(LicenseError,match="rollback"):g.check()
    with pytest.raises(LicenseError,match="rollback"):new().check()
    with pytest.raises(LicenseError,match="rollback"):new().check(token)
    clock[:]=[1000060.,160.];g=new();g.check()
    clock[:]=[1000060.,170.]
    with pytest.raises(LicenseError,match="rollback"):g.check()
    clock[:]=[1000110.,210.]
    with pytest.raises(LicenseError,match="expired"):new().check()
    clock[:]=[1000070.,211.]
    with pytest.raises(LicenseError,match="rollback"):new().check()
@pytest.mark.skipif(os.name!="nt",reason="Windows DPAPI")
def test_dpapi_tamper_and_persistent_state(tmp_path,monkeypatch):
    import winreg
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    key=Ed25519PrivateKey.generate().public_key();store=WindowsState(key)
    try:
        assert store.load() is None
        value={"token":"example","highwater":1000000}
        with store.lock():store.save(value)
        assert WindowsState(key).load()==value
        blob=dpapi(b"test state",True);assert dpapi(blob,False)==b"test state"
        with pytest.raises(LicenseError):dpapi(blob[:-1]+bytes([blob[-1]^1]),False)
        store.path.unlink()
        with pytest.raises(LicenseError,match="missing"):store.load()
    finally:
        try:winreg.DeleteKey(winreg.HKEY_CURRENT_USER,store.registry)
        except FileNotFoundError:pass


def test_production_startup_without_optional_crypto(tmp_path):
    import subprocess
    import sys
    script = """
import builtins, sys
from pathlib import Path
original = builtins.__import__
def blocked(name, *args, **kwargs):
    if name == 'cryptography' or name.startswith('cryptography.'):
        raise ModuleNotFoundError('cryptography intentionally unavailable')
    return original(name, *args, **kwargs)
builtins.__import__ = blocked
from desktop.security.demo_license import require_valid, LicenseError, policy
root = Path(sys.argv[1])
assert require_valid(root) is None
policy(root).parent.mkdir()
policy(root).write_text('demo issuer public key')
try:
    require_valid(root)
except LicenseError as exc:
    assert 'dependency missing' in str(exc)
else:
    raise AssertionError('Demo startup must fail closed without crypto')
"""
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
