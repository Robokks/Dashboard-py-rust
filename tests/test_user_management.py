import pytest
from desktop.auth import Accounts

def test_create_edit_delete(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","admin-password-123")
    a=Accounts(tmp_path)
    a.create("admin","operator1","operator-password-123","Operator",["view"])
    with pytest.raises(ValueError):a.create("admin","OPERATOR1","operator-password-123","Operator",["view"])
    token=a.login("operator1","operator-password-123")
    assert token
    a.edit("admin","operator1","","Supervisor",["view","reports"])
    assert a.identify(token) is None
    token=a.login("operator1","operator-password-123")
    assert a.identify(token)["role"]=="Supervisor"
    a.delete("admin","operator1")
    assert a.identify(token) is None
    assert not a.login("operator1","operator-password-123")
    assert [u["name"] for u in Accounts(tmp_path).list()]==["admin"]
    with pytest.raises(ValueError):a.create("admin","operator1","operator-password-123","Operator",["view"])

def test_protected_accounts(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","admin-password-123")
    a=Accounts(tmp_path)
    a.create("admin","manager","manager-password-123","Supervisor",["view","users"])
    with pytest.raises(ValueError):a.delete("admin","admin")
    with pytest.raises(ValueError):a.delete("manager","manager")
    with pytest.raises(ValueError):a.create("manager","newadmin","newadmin-password-123","Admin",["view"])
    with pytest.raises(ValueError):a.create("manager","reporter","reporter-password-123","Operator",["reports"])


def test_main_toolbar_icon_visibility(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","admin-password-123")
    a=Accounts(tmp_path)
    a.create("admin","op","operator-password-123","Operator",["view","reports","logs","simulate"])
    token=a.login("op","operator-password-123")
    assert a.identify(token)["tools"]==["fault","logs","models","reports"]
    a.edit("admin","op","","Operator",["view","configure","simulate"],["download","io"])
    assert a.identify(token) is None
    a=Accounts(tmp_path)
    token=a.login("op","operator-password-123")
    assert a.identify(token)["tools"]==["download","io"]
    with pytest.raises(ValueError):a.edit("admin","op","","Operator",["view"],["tags"])
    a.edit("admin","op","","Operator",["view","configure","simulate"],[])
    assert a.list()[1]["tools"]==[]

def test_toolbar_manager_cannot_grant_hidden_icon(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","admin-password-123")
    a=Accounts(tmp_path)
    a.create("admin","manager","manager-password-123","Supervisor",["view","users","configure"],["users","download"])
    with pytest.raises(ValueError):a.create("manager","op","operator-password-123","Operator",["view","configure"],["tags"])


def test_three_character_password(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","admin-password-123")
    a=Accounts(tmp_path)
    with pytest.raises(ValueError):a.create("admin","short","12","Operator",["view"])
    a.create("admin","operator3","123","Operator",["view"])
    assert a.login("operator3","123")
