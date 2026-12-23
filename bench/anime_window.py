from ambiluz.demo import DemoEngine,DemoConfig
from ambiluz import __version__
import numpy as np,sys,subprocess,shutil
print(__version__)
cfg=DemoConfig()
cfg.data.update(model='SKA134',reverse=True,offset=0,brightness=87,wb_r=100,wb_g=82,wb_b=25,sync_smooth=10,sync_smooth_enabled=True,sync_protection=True,sync_gamma=10,sync_minlevel=2,sync_saturation=100,sync_region='auto',sync_blackborder=True,sync_sampling='auto',fps=30)

import hashlib
cfg.data.update(sync_sampling="anime", anime_depth=34)
def playback(full):
    e=DemoEngine(cfg); e._fade=1.
    out=[];e.dev.wait_until_ready=lambda:None;e.dev._write_all=out.append
    for i in range(300):
        c=[(27,36,49),(81,151,210),(25,58,130),(211,59,21),(0,0,0),(255,255,255)][i//50]
        f=np.full((66,160,3),c,np.uint8)
        if i<200:
            f[12:54,18:142]=(130,96,89) if (i//7)%2 else (20,159,71)
            if i%42 < 21: f[52:55,45:106:2]=250
            if 50<=i<120: f[:9]=f[-9:]=0
            if 130<=i<140:f[:15,132:]=230
        e.capture.sync_snapshot=lambda:(f,i,full,0)
        e._frame(1.+i/30.,1/30.)
        assert e.active_sampling=='anime'
        assert not e._quick_chroma(e._tick_time) and getattr(e,'_motion_release',None) is None
    assert len(out)==300
    print(full, len(out),hashlib.sha256(b''.join(out)).hexdigest())
playback(False); playback(True)
def trial(width=160, opening=True,steps=4,delay=0,kind="fade",colors=((49,92,146),(27,36,49)),focus=True):
    e=DemoEngine(cfg); e._fade=1.
    out=[];e.dev.wait_until_ready=lambda:None;e.dev._write_all=out.append
    modes=[]
    for i in range(-18,18):
        p=np.clip((i+1)/steps,0.,1.)
        if not opening:p=1-p
        foreground=np.full((66,160,3),colors[0],np.uint8)
        background=np.full((66,160,3),colors[1],np.uint8)
        if kind=="zoom":
            span=round(p*width)
            height=round(p*66)
            foreground[:66-height]=background[:66-height]
            foreground[:,span:]=background[:,span:]
        foreground[:,width:]=background[:,width:]
        f=np.rint(foreground*p+background*(1-p)).astype(np.uint8)
        e.capture.sync_snapshot=lambda:(f,30+i,False,int(i>=delay and focus))
        e._frame(1.+i/30.,1/30.)
        if 0<=i<=9:modes.append(e._step[:1]+('+' if e._quick_chroma(1+i/30.) else ' '))
    r=np.stack([np.frombuffer(a,np.uint8,offset=6).reshape(93,3).astype(float) for a in out[17:]])
    d=np.abs(r[-1]-r).max(axis=2)
    significant=d[0]>14
    t=np.argmax(d[1:,significant]<=d[0,significant]*.5,axis=0)
    return int(round(np.median(t)*1000/30)),''.join(modes),r[1:11,82,1].astype(int)

for op in (True,False):
    print("anime+focus",op, trial(80,op,4))
