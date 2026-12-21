import numpy as np
from ambiluz.layout import Layout
from ambiluz.edge_monitor import EdgeMonitor
import pytest

def simulate(values,reverse=True,step=1/30,side=slice(72,93)):
    diag={}
    watcher=EdgeMonitor(diag)
    layout=Layout('perim3',[21,51,21],reverse=reverse)
    for i,v in enumerate(values):
        rgb=np.ones((93,3),np.uint8)
        rgb[side]=v
        src=rgb.tobytes()
        watcher.watch(src,i*step,layout,i,'full','test',[])
        assert src==rgb.tobytes()
    return diag

@pytest.mark.parametrize("n",[1,2,3,4,5,6])
def test_dark_left(n):
    d=simulate([1]*6+[16]*n+[1]*5)
    assert d['left_events']==1 and d['right_events']==0
    item=d['edge_events'][0]
    assert item['kind']=='rise' and item['delta']==15 and item['leds']==21

def test_partial_dip():
    d=simulate([16]*4+[1]*3+[15]*4,side=slice(76,78))
    assert d['left_events']==1 and d['edge_events'][0]['kind']=='dip'
    assert d['edge_events'][0]['adjacent']

def test_direction():
    d=simulate([0,18,0],reverse=False)
    assert d['left_events']==0 and d['right_events']==1

@pytest.mark.parametrize("vals",[[0]*14,[1,2,1],[1,6,1],[0]*4+[16]*15,[30]*10+[0]*15])
def test_no_false_return(vals):
    assert not simulate(vals)['edge_events']

def test_long_gap():
    assert not simulate([1,16,1],step=.2)['edge_events']

def test_rounded_return_is_one_event():
    d=simulate([16,16,1,0,0,0,13,16,16])
    assert d['left_events']==1
