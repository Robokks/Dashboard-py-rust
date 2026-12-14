import json
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from updater import inventory

def build(baseline,candidate,out):
    before,after=inventory(baseline),inventory(candidate)
    changes=[{"path":p,"old":before.get(p),"new":after.get(p)}
             for p in sorted(before.keys()|after.keys()) if before.get(p)!=after.get(p)]
    if not changes:raise ValueError("No patch changes")
    manifest={"version":"0.9.0","baseline_build":213,"target_build":220,"before":before,"after":after,"changes":changes}
    with ZipFile(out,"w",compression=ZIP_DEFLATED,compresslevel=6) as z:
        z.writestr("manifest.json",json.dumps(manifest,separators=(",",":")))
        for c in changes:
            if c["new"]:z.write(candidate/c["path"],"payload/"+c["path"])
    summary={"version":"0.9.0","baseline_build":213,"target_build":220,"changed_files":len(changes),"payload_bytes":out.stat().st_size}
    Path("patch-summary.json").write_text(json.dumps(summary,indent=2),encoding="utf8")
    print(json.dumps(summary))
if __name__=="__main__":build(*map(Path,sys.argv[1:]))
