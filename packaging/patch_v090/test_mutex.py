import os
import subprocess
import sys
from pathlib import Path
from updater import closed_apps,updater_instance,reserve_mutexes,APP_MUTEXES

def reject(factory,label):
    try:
        with factory():raise AssertionError("Concurrent lock was accepted")
    except RuntimeError as exc:assert label in str(exc),str(exc)

def main():
    if os.name!="nt":raise RuntimeError("Windows qualification required")
    for _ in range(3):
        with updater_instance():
            reject(updater_instance,"Dashboard Patch Updater")
            with closed_apps():reject(closed_apps,"Dashboard")
            with closed_apps():pass
        with updater_instance():pass
    for name,label in APP_MUTEXES:
        with reserve_mutexes(((name,label),)):
            reject(closed_apps,label)
        with closed_apps():pass
    with updater_instance():
        proc=subprocess.run([sys.executable,str(Path(__file__)),"child"],capture_output=True,text=True)
        assert proc.returncode==0,proc.stdout+proc.stderr

if __name__=="__main__":
    if len(sys.argv)>1:reject(updater_instance,"Dashboard Patch Updater")
    else:main()
