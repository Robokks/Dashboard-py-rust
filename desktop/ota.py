"""Explicit administrator download of a qualified GitHub installer; never auto-execute."""
import hashlib
import json
import re
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

CURRENT_VERSION = "0.9.5"
REPOSITORY = "Robokks/Dashboard-py-rust"
API = "https://api.github.com/repos/" + REPOSITORY + "/releases/latest"
ASSET = "Dashboard-Setup.exe"
MAX_SIZE = 2 * 1024**3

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
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("Release response too large")
    return select_release(json.loads(raw))

def download(release, progress=lambda done, total: None):
    tag = release["tag"]
    version(tag)
    expected = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{ASSET}"
    if release["url"] != expected or not 0 < release["size"] <= MAX_SIZE:
        raise ValueError("Invalid download source")
    folder = Path(tempfile.mkdtemp(prefix="Dashboard-update-"))
    target = folder / ASSET
    pending = target.with_suffix(".partial")
    digest = hashlib.sha256()
    size = 0
    try:
        request = Request(expected, headers={"User-Agent": "Dynaspede-Dashboard"})
        with urlopen(request, timeout=30) as response, pending.open("xb") as out:  # nosec B310 -- validated HTTPS GitHub asset
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > release["size"]:
                    raise ValueError("Installer larger than advertised")
                digest.update(block)
                out.write(block)
                progress(size, release["size"])
        if size != release["size"] or digest.hexdigest() != release["digest"]:
            raise ValueError("Installer integrity verification failed")
        pending.rename(target)
        return target
    except BaseException:
        pending.unlink(missing_ok=True)
        folder.rmdir()
        raise
