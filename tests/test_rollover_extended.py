import pytest
from desktop.store import Store

def test_repeat(tmp_path):
    s=Store(tmp_path/'master.sqlite'); a=s.register('r1','001','P','M','tester','A'); assert s.register('r1','001','P','M')==a
    assert s.register('r2','001','P','M')['repeat_no']==1
    with pytest.raises(ValueError): s.register('r1','002','P','M')
    assert s.detail(a['id'])['general']['operator']=='tester';s.close()

def test_rollover(tmp_path):
    year=[2026];s=Store(tmp_path/'master.sqlite',1,lambda:year[0]);a=s.register('r1','001','P','M');uid=a['id']
    s.report('1',uid,{'v':1});s.report('1',uid,{'v':9});s.report('2',uid,{'v':2});year[0]=2027;s.report('3',uid,{'v':3})
    d=s.detail(uid);assert d['report']==[{'v':1},{'v':2},{'v':3}];assert d['general']['performance_databases']==['general_performance_1_2026','general_performance_1_2027','general_performance_2_2026'];s.close()
    s=Store(tmp_path/'master.sqlite');assert len(s.detail(uid)['report'])==3;s.close()

def test_rollback(tmp_path):
    s=Store(tmp_path/'master.sqlite');a=s.register('r1','001','P','M');uid=a['id']
    with pytest.raises(ValueError):s.report('1',uid,{'bad':float('nan')})
    assert s.detail(uid)['report']==[];s.report('1',uid,{'good':1});assert s.detail(uid)['report']==[{'good':1}];s.close()

def test_request_collision(tmp_path):
    s=Store(tmp_path/'master.sqlite');a=s.register('a','001','P','M');b=s.register('b','001','P','M');s.report('1',a['id'],{})
    with pytest.raises(ValueError):s.report('1',b['id'],{})
    assert s.detail(b['id'])['report']==[];s.close()
