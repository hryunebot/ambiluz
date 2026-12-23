"""Offline fade and zoom on a full and half desktop. Median time in ms to halfway change per affected LED, simulated COM at 30 Hz."""
from ambiluz.demo import DemoEngine,DemoConfig
from ambiluz import __version__
import numpy as np,sys,subprocess,shutil
print(__version__)
cfg=DemoConfig()
cfg.data.update(model='SKA134',reverse=True,offset=0,brightness=87,wb_r=100,wb_g=82,wb_b=25,sync_smooth=10,sync_smooth_enabled=True,sync_protection=True,sync_gamma=10,sync_minlevel=2,sync_saturation=100,sync_region='auto',sync_blackborder=True,sync_sampling='auto',fps=30)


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
        if 0<=i<=9:modes.append(e._step[:1]+('+' if getattr(e, "_quick_chroma", lambda t: False)(1+i/30.) else ' '))
    r=np.stack([np.frombuffer(a,np.uint8,offset=6).reshape(93,3).astype(float) for a in out[17:]])
    d=np.abs(r[-1]-r).max(axis=2)
    significant=d[0]>14
    t=np.argmax(d[1:,significant]<=d[0,significant]*.5,axis=0)
    return int(round(np.median(t)*1000/30)),''.join(modes),r[1:11,82,1].astype(int)
for kind in ('fade','zoom'):
 for width in (160,80):
    for opening in [True,False]:
        for n in (1,4):
            m,trace,levels=trial(width,opening,n,kind=kind)
            base=trial(width,opening,n,kind=kind,focus=False)[0]
            print(kind,width,'open' if opening else 'close',n,'t50',m,'noFocus',base,trace,levels)
