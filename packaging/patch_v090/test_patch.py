import json
from pathlib import Path
import sys
from zipfile import ZipFile
from updater import apply,inventory

def test(baseline,candidate,archive):
    before=inventory(baseline);after=inventory(candidate)
    sentinel=baseline/"preserve-user-data.txt";sentinel.write_text("keep",encoding="utf8")
    try:
        apply(baseline,archive,fault_after=0)
        raise AssertionError("Expected injected failure")
    except RuntimeError as exc:
        assert str(exc)=="Injected test failure",str(exc)
    assert inventory(baseline)==before and sentinel.read_text()=="keep"
    # Do not mutate qualified baseline here; packaged executable test applies it.
    with ZipFile(archive) as z:
        m=json.loads(z.read("manifest.json"))
    assert m["before"]==before and m["after"]==after
    exe=baseline/"Dashboard.exe";original=exe.read_bytes()
    try:
        with exe.open("ab") as stream:stream.write(b"modified")
        try:apply(baseline,archive);raise AssertionError("Expected mismatch refusal")
        except ValueError as exc:assert "do not match" in str(exc)
    finally:exe.write_bytes(original)
    assert inventory(baseline)==before and sentinel.read_text()=="keep"
    sentinel.unlink()
if __name__=="__main__":test(*map(Path,sys.argv[1:]))
