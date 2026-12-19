import pytest
from desktop.project_lock import ProjectLock

def test_single_project_owner(tmp_path):
    a=ProjectLock(tmp_path);b=ProjectLock(tmp_path)
    a.acquire()
    try:
        with pytest.raises(RuntimeError,match="already open"):b.acquire()
    finally:a.close()
    b.acquire();b.close()
