from desktop.auth import Accounts,PERMISSIONS
from desktop.tag_workbook import export_tags,import_tags
from openpyxl import load_workbook
from io import BytesIO
from zipfile import ZipFile,ZIP_DEFLATED
import pytest

def test_auth_lifecycle(tmp_path,monkeypatch):
    monkeypatch.setenv('DASHBOARD_BOOTSTRAP_PASSWORD','security-test-password')
    a=Accounts(tmp_path)
    assert a.login('admin','wrong') is None
    token=a.login('admin','security-test-password')
    assert set(a.identify(token)['permissions'])==PERMISSIONS
    assert 'security-test-password' not in a.path.read_text()
    a.put('reader','reader-pass-123','Operator',['view'])
    r=a.login('reader','reader-pass-123');assert a.identify(r)['permissions']==['view']
    a.put('reader','reader-pass-456','Operator',['view']);assert a.identify(r) is None
    a.logout(token);assert a.identify(token) is None
    with pytest.raises(ValueError):a.put('admin','admin-pass-123','Operator',['view'])

def test_login_rate_limit(tmp_path,monkeypatch):
    monkeypatch.setenv('DASHBOARD_BOOTSTRAP_PASSWORD','security-test-password')
    a=Accounts(tmp_path)
    for _ in range(5):assert a.login('admin','bad') is None
    assert a.login('admin','security-test-password') is None

def test_workbook_validation():
    rows=[{'sheet':'Telegram','name':'speed','address':'SIM.speed','type':'real','count':1,'source':'speed'}]
    data=export_tags(rows);assert import_tags(data)==rows
    assert import_tags(export_tags([]))==[]
    with pytest.raises(ValueError):import_tags(export_tags(rows*2))
    with pytest.raises(ValueError):import_tags(export_tags([{**rows[0],'address':'D100'}]))
    book=load_workbook(BytesIO(data));book['Telegram']['A2']='=1+1';b=BytesIO();book.save(b)
    with pytest.raises(ValueError):import_tags(b.getvalue())

def test_workbook_zip_expansion():
    b=BytesIO()
    with ZipFile(b,'w',ZIP_DEFLATED) as z:z.writestr('oversize',b'0'*(33*1024*1024))
    with pytest.raises(ValueError,match='expansion'):import_tags(b.getvalue())
