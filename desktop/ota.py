"""Explicit user-initiated download of a qualified GitHub installer; never auto-execute."""
import hashlib
import json
import re
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

CURRENT_VERSION = "0.9.7"
REPOSITORY = "Robokks/Dashboard-py-rust"
API = "https://api.github.com/repos/" + REPOSITORY + "/releases/latest"
ASSET = "Dashboard-Setup.exe"
MAX_SIZE = 2 * 1024**3
MAX_RELEASE_RESPONSE = 2 * 1024**2
CHECK_TIMEOUT_MS = 15000
DOWNLOAD_IDLE_TIMEOUT_MS = 30000
RELEASES_PAGE = "https://github.com/" + REPOSITORY + "/releases"

def version(tag):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    if not match:
        raise ValueError("Not a stable numeric release")
    return tuple(map(int, match.groups()))

def select_release(data, current=CURRENT_VERSION):
    if data.get("draft") or data.get("prerelease"):
        return None
    tag = data["tag_name"]
    try:
        if version(tag) <= version(current):
            return None
    except ValueError:
        return None
    assets = [a for a in data["assets"] if a["name"] == ASSET]
    if len(assets) != 1:
        raise ValueError("Qualified installer unavailable")
    asset = assets[0]
    expected = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{ASSET}"
    digest = asset.get("digest") or ""
    if asset["browser_download_url"] != expected or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Installer URL or GitHub SHA-256 digest unavailable")
    if not 0 < asset["size"] <= MAX_SIZE:
        raise ValueError("Invalid installer size")
    return {"tag": tag, "url": expected, "digest": digest[7:], "size": asset["size"]}

def check():
    request = Request(API, headers={"Accept": "application/vnd.github+json", "User-Agent": "Dynaspede-Dashboard"})
    with urlopen(request, timeout=20) as response:  # nosec B310 -- fixed HTTPS GitHub API
        raw = response.read(MAX_RELEASE_RESPONSE + 1)
    if len(raw) > MAX_RELEASE_RESPONSE:
        raise ValueError("Release response too large")
    return select_release(json.loads(raw))

class VerifiedDownload:
    """Streaming SHA-256 verification, with explicit cancellation/partial cleanup."""
    def __init__(self,release):
        tag=release["tag"]
        version(tag)
        expected=f"https://github.com/{REPOSITORY}/releases/download/{tag}/{ASSET}"
        if (release["url"]!=expected or not 0<release["size"]<=MAX_SIZE
                or not re.fullmatch(r"[0-9a-f]{64}",release["digest"])):
            raise ValueError("Invalid download source")
        self.url=expected
        self.total=release["size"]
        self.expected=release["digest"]
        self.folder=Path(tempfile.mkdtemp(prefix="Dashboard-update-"))
        self.target=self.folder/ASSET
        self.pending=self.target.with_suffix(".partial")
        self.digest=hashlib.sha256()
        self.size=0
        self.stream=None
        try:self.stream=self.pending.open("xb")
        except BaseException:
            self.cancel()
            raise

    def write(self,block):
        if self.stream is None:raise ValueError("Download is closed")
        if self.size+len(block)>self.total:raise ValueError("Installer larger than advertised")
        self.stream.write(block)
        self.digest.update(block)
        self.size+=len(block)

    def finish(self):
        if self.size!=self.total or self.digest.hexdigest()!=self.expected:
            raise ValueError("Installer integrity verification failed")
        self.stream.close()
        self.stream=None
        self.pending.rename(self.target)
        return self.target

    def cancel(self):
        if self.stream is not None:
            self.stream.close()
            self.stream=None
        self.pending.unlink(missing_ok=True)
        if self.folder.exists() and not self.target.exists():
            self.folder.rmdir()

def download(release, progress=lambda done, total: None):
    transfer=VerifiedDownload(release)
    try:
        request=Request(transfer.url,headers={"User-Agent":"Dynaspede-Dashboard"})
        with urlopen(request,timeout=30) as response:  # nosec B310 -- validated HTTPS GitHub asset
            while True:
                block=response.read(1024*1024)
                if not block:break
                transfer.write(block)
                progress(transfer.size,transfer.total)
        return transfer.finish()
    except BaseException:
        transfer.cancel()
        raise
