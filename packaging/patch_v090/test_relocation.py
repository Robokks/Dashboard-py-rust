import os
from pathlib import Path
import tempfile
from relocate import relocate,fingerprint,is_link

def main():
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        root=base/"Original App";root.mkdir()
        (root/"Dashboard.exe").write_bytes(b"fake exe")
        for name in ("ReportViewer","DataViewer","UserManager","_internal"):
            folder=root/name;folder.mkdir();(folder/"support.bin").write_bytes(name.encode())
        (root/"unins000.dat").write_bytes(b"support metadata")
        data=base/"Project data";data.mkdir();(data/"sentinel").write_text("keep")
        os.environ["DASHBOARD_DATA"]=str(data)
        expected=fingerprint(root)
        dest=base/"Target Application"
        try:relocate(root,dest,fail_before_alias=True);raise AssertionError("Expected rollback")
        except RuntimeError as exc:assert str(exc)=="Injected relocation failure",str(exc)
        assert fingerprint(root)==expected and not dest.exists()
        try:relocate(root,data);raise AssertionError("Expected refusal")
        except ValueError as exc:assert "project data" in str(exc)
        dest.mkdir()
        try:relocate(root,dest);raise AssertionError("Expected refusal")
        except ValueError as exc:assert "exists" in str(exc)
        dest.rmdir()
        result=relocate(root,dest)
        assert result["relocated"] and is_link(root) and root.resolve()==dest.resolve()
        assert fingerprint(dest)==expected and (root/"Dashboard.exe").read_bytes()==b"fake exe"
        assert (data/"sentinel").read_text()=="keep"
        assert relocate(root,dest)["status"]=="already relocated"
        root.rmdir()
if __name__=="__main__":main()
