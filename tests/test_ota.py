import hashlib
import io
import pytest
from desktop import ota

def release(tag="v0.9.8"):
    payload=b"installer"
    return {"tag_name":tag,"assets":[{"name":ota.ASSET,"browser_download_url":f"https://github.com/{ota.REPOSITORY}/releases/download/{tag}/{ota.ASSET}","size":len(payload),"digest":"sha256:"+hashlib.sha256(payload).hexdigest()}]}

def test_newer_stable_only():
    assert ota.select_release(release())["tag"]=="v0.9.8"
    assert ota.select_release(release("v0.9.7")) is None
    assert ota.select_release(release("v0.9.6")) is None
    assert ota.select_release(release("v0.9.5")) is None
    assert ota.select_release(release("v0.9.4")) is None
    assert ota.select_release(release("v0.9.3")) is None
    assert ota.select_release(release("v0.9.2")) is None
    assert ota.select_release(release("v0.9.1")) is None
    assert ota.select_release(release("v0.9.0")) is None
    assert ota.select_release(release("v0.9.7-beta")) is None
    assert ota.select_release({**release(),"prerelease":True}) is None

def test_reject_untrusted_asset():
    data=release()
    data["assets"][0]["browser_download_url"]="https://example.com/installer.exe"
    with pytest.raises(ValueError):ota.select_release(data)

def test_download_integrity(tmp_path, monkeypatch):
    folder=tmp_path/"update"
    folder.mkdir()
    monkeypatch.setattr(ota.tempfile,"mkdtemp",lambda **kwargs:str(folder))
    monkeypatch.setattr(ota,"urlopen",lambda *args,**kwargs:io.BytesIO(b"installer"))
    path=ota.download(ota.select_release(release()))
    assert path.read_bytes()==b"installer"
    path.unlink()
    monkeypatch.setattr(ota,"urlopen",lambda *args,**kwargs:io.BytesIO(b"corrupted"))
    with pytest.raises(ValueError):ota.download(ota.select_release(release()))
    assert not folder.exists()

def test_stream_cancel_removes_partial(tmp_path,monkeypatch):
    folder=tmp_path/"cancelled"
    folder.mkdir()
    monkeypatch.setattr(ota.tempfile,"mkdtemp",lambda **kwargs:str(folder))
    stream=ota.VerifiedDownload(ota.select_release(release()))
    stream.write(b"inst")
    assert stream.pending.exists()
    stream.cancel()
    assert not folder.exists()

def test_stream_rejects_oversize_and_bad_digest(tmp_path,monkeypatch):
    folder=tmp_path/"oversize"
    folder.mkdir()
    monkeypatch.setattr(ota.tempfile,"mkdtemp",lambda **kwargs:str(folder))
    stream=ota.VerifiedDownload(ota.select_release(release()))
    with pytest.raises(ValueError,match="larger"):stream.write(b"installer-plus-extra")
    stream.cancel()
    assert not folder.exists()
    with pytest.raises(ValueError,match="Invalid download source"):
        ota.VerifiedDownload({**ota.select_release(release()),"digest":"wrong"})
