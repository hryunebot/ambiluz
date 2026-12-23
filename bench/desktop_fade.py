"""Synthetic desktop transitions. No hardware, capture, or record of the desktop.
Timing is per LED to first packet within 10% of final color, measured from first
changed sample. Report simulated p50 & p90 at 30 Hz among LEDs changing by >20.
Use the same script in either build, with the corresponding portable runtime.
"""
import numpy as np
from ambiluz.demo import DemoEngine,DemoConfig
from ambiluz import __version__
print(__version__)
cfg=DemoConfig()
cfg.data.update(model='SKA134',reverse=True,offset=0,brightness=87,wb_r=100,wb_g=82,wb_b=25,sync_smooth=10,sync_smooth_enabled=True,sync_protection=True,sync_gamma=10,sync_minlevel=2,sync_saturation=100,sync_region='auto',sync_blackborder=True,sync_sampling='auto',fps=30)
def seq(steps):
 e=DemoEngine(cfg); e._fade=1.
 out=[];e.dev.wait_until_ready=lambda:None;e.dev._write_all=out.append
 for i,(val,focus) in enumerate(steps):
    f=np.full((66,160,3),val,np.uint8)
    e.capture.sync_snapshot=lambda:(f,i,False,focus)
    e._frame(i/30.,1/30.)
 assert all(len(p)==285 and p[:6]==b"Ada\x00\x00\x5d" for p in out)
 return np.stack([np.frombuffer(p,np.uint8,offset=6).reshape(-1,3).astype(int) for p in out])
for kind in ('full','side','title','left','narrow','nearblack','grey','black','dim_blue'):
 a=np.full((66,160,3),(76,190,255) if kind!='dim_blue' else (26,74,112),np.uint8)
 b=np.full_like(a,(12,17,24))
 if kind=='side':b[:,120:] = (43,54,67)
 if kind=='title':b[:7] = (43,54,67)
 if kind=='left':b[:,80:]=a[:,80:]
 if kind=='narrow':b[:,25:]=a[:,25:]
 if kind=='nearblack':b[:,:80]=(11,15,20);b[:,80:]=a[:,80:]
 if kind=='grey':b[:,:80]=17;b[:,80:]=a[:,80:]
 if kind=='black':b[:,:80]=0;b[:,80:]=a[:,80:]
 if kind=='dim_blue':b[:9]=(40,48,56)
 for focus in [0,1]:
  r=seq([(a,0)]*20+[(b,focus)]*20)[19:]
  diff=np.abs(r-r[-1]).max(axis=2)
  mask=diff[0]>20
  t90=np.argmax(diff[1:,mask]<=diff[0,mask]*.10,axis=0)
  print(kind,focus, 't90 p50/p90',np.rint(np.percentile(t90,[50,90])*1000/30).astype(int),'green',r[:12,82,1])