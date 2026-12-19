import pytest
from desktop.storage.relational import RelationalStore
from desktop.storage.backup import backup_relational,verify_archive,restore_relational

def test_verified_logical_backup_and_empty_restore(tmp_path):
    source=RelationalStore("sqlite:///"+str(tmp_path/"source.db"))
    target=RelationalStore("sqlite:///"+str(tmp_path/"target.db"))
    try:
        master=source.register("req","SERIAL","P","M","operator","A")
        source.report("report",master["id"],{"speed":20})
        source.fault(205,{"speed":10})
        source.end(master["id"])
        archive=tmp_path/"backups"/backup_relational(source,tmp_path/"backups")
        assert verify_archive(archive)=={"master":1,"legacy_report":1,"fault":1,"gp_reference":0,"gp_report":0}
        restore_relational(target,archive)
        assert source.detail(master["id"])==target.detail(master["id"])
        with pytest.raises(ValueError,match="empty"):restore_relational(target,archive)
        with (archive/"snapshot.sqlite").open("ab") as f:f.write(b"tampered")
        with pytest.raises(ValueError,match="checksum"):verify_archive(archive)
    finally:
        source.close();target.close()
