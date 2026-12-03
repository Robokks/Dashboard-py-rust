import asyncio
import json
from pathlib import Path
import struct
import pytest
from desktop.plc_blocks import PlcReadPlan, BlockPlan

def plan():
    root=Path(__file__).resolve().parents[1]
    return PlcReadPlan(json.loads((root/'config/profiles/seal-press-demo.json').read_text())['plc_read_blocks'])

def words(value):
    return struct.unpack('<HH',struct.pack('<f',value))

def test_block_read_only_two_requests_and_last_fault():
    p=plan()
    calls=[]
    async def read(start,count):
        calls.append((start,count))
        if start=='D1600':
            a=[0]*200
            a[:2]=words(12.5)
            a[8:10]=words(48.25)
            return a
        return [65535]*49+[205]
    s=asyncio.run(p.read(read))
    assert calls==[('D1600',200),('D1500',50)]
    assert s['lh_servo_position']==12.5 and s['rh_servo_position']==48.25
    assert s['faults']==[-1]*49+[205]

def test_bad_block_rejected_and_nonfinite_measurement_invalid():
    p=plan()
    with pytest.raises(ValueError):
        p.decode([0]*199,[65535]*50)
    with pytest.raises(ValueError):
        p.decode([0]*200,[65535]*49+[65536])
    a=[0]*200;a[:2]=words(float('nan'))
    assert p.decode(a,[65535]*50)['lh_servo_position'] is None

def test_high_word_first_and_bounds():
    c={'start':'D10','count':2,'word_order':'high_first','fields':[{'name':'p','address':'D10','type':'real32'}]}
    assert BlockPlan.compile(c).decode(list(reversed(words(-12.5))))['p']==-12.5
    c['fields'][0]['address']='D11'
    with pytest.raises(ValueError):
        BlockPlan.compile(c)

def test_uint64_and_signed64_word_order():
    for kind,expected in [("uint64",2**64-1),("int64",-1)]:
        config={"start":"D10","count":4,"word_order":"low_first","fields":[{"name":"value","address":"D10","type":kind}]}
        assert BlockPlan.compile(config).decode([65535]*4)["value"]==expected
    config={"start":"D10","count":4,"word_order":"high_first","fields":[{"name":"value","address":"D10","type":"uint64"}]}
    assert BlockPlan.compile(config).decode([0,0,1,2])["value"]==65538
