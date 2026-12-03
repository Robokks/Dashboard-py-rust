"""Offline empty-target logical restore. No existing database is overwritten.

Usage: python -m desktop.storage.restore BACKUP_FOLDER
Set DASHBOARD_DB_BACKEND and DASHBOARD_DATABASE_URL to a newly provisioned
empty MySQL or SQL Server project database on the intended recovery server.
"""
import argparse
import os
from pathlib import Path
from . import open_storage
from .backup import restore_relational,verify_archive

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup",type=Path)
    parser.add_argument("--verify-only",action="store_true")
    args=parser.parse_args()
    if args.verify_only:
        print(verify_archive(args.backup));return
    backend=os.getenv("DASHBOARD_DB_BACKEND")
    if backend not in ("mysql","mssql"):parser.error("Explicit remote empty target required")
    store=open_storage(Path("unused"),backend)
    try:print(restore_relational(store,args.backup))
    finally:store.close()

if __name__=="__main__":main()
