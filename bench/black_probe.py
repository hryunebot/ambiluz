"""Run from either portable build with runtime/python.exe -B -X utf8 <path>/black_probe.py.
Synthetic 30Hz source and SKA134 encoder with RAM sink. No wall/LED measurement.
"""
import numpy as np
from ambiluz.demo import DemoEngine,DemoConfig
from ambiluz import __version__
print(__version__,flush=True)
cfg=DemoConfig()
cfg.data.update(model='SKA134',reverse=True,offset=0,brightness=87,wb_r=100,wb_g=82,wb_b=25,sync_smooth=10,sync_smooth_enabled=True,sync_protection=True,sync_gamma=10,sync_minlevel=2,sync_saturation=100,sync_region='auto',sync_blackborder=True,sync_sampling='auto',fps=30)
def run(lead,black,end,full=False,focus=-1,revert=0,d=0,burst=2,square=False):
    e=DemoEngine(cfg);e._fade=1.
    out=[];e.dev.wait_until_ready=lambda: None;e.dev._write_all=lambda data: out.append(bytes(data))
    seq=[lead]*9+[d]*black+[end]*burst+[d]*revert+[end]*12
    track=[];sp=[]
    for i,val in enumerate(seq):
        f=np.full((66,160,3),val,np.uint8)
        if square: f[:,100:]=[85,60,35]
        serial=int(focus>=0 and i>=9+focus)
        e.capture.sync_snapshot=lambda:(f,i,full,serial)
        e._frame(i/30.,1/30.)
        assert len(out)==i+1 and len(out[-1])==285 and out[-1][:6]==b"Ada\x00\x00\x5d"
        p=np.frombuffer(out[-1],np.uint8,offset=6).reshape(-1,3)
        track.append(p[85].tolist());sp.append(e._step)
    return np.array(track[8:]),sp[8:]

if __name__=='__main__':
    amber=(255,105,10)
    print("LED 86 red channel, actual encoded bytes, 30Hz simulated clock")
    for full in (False,True):
        for n in (1,2,3,4,5,6,8,12,20,40):
            for focus in (-1,0,n):
                t,_=run(150,n,amber,full,focus)
                print("black gap full=%d gap=%d focus=%d"%(full,n,focus),
                      *t[:n+1,0],"|", *t[n+1:n+11,0])
    for full in (False,True):
        for square in (False,True):
            for d in (0,8,12,22):
                for end in (amber,255,120):
                    for burst in (1,2):
                        for drop in (0,1,2,3,6,12):
                            t,step=run(d,5,end,full,-1,drop,d,burst,square)
                            print("dark start full=%d split=%d dark=%d end=%s burst=%d return=%d"%
                                  (full,square,d,end,burst,drop),t[5,0],"|",*t[6:6+burst,0],
                                  "|",*t[6+burst:6+burst+drop,0],"|",*t[6+burst+drop:15+burst+drop,0])

