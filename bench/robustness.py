"""A second fixed scene set. Pair brief banners with real changes of identical onset."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import numpy as np

# The embedded Windows runtime omits the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import replay
from replay import HERE, ROOT, DEST, sha

RGB = HERE/"variants.npz"
MANIFEST = HERE/"variants.json"


def freeze():
    if RGB.exists() or MANIFEST.exists():
        raise SystemExit("Holdout already exists")
    rng = np.random.default_rng(357931)
    stream, scenes = [], []
    for case in range(24):
        height, width = int(rng.integers(9,25)), int(rng.integers(14,50))
        level = int(rng.integers(22,103))
        brightness = int(rng.integers(168,256))
        tint = rng.integers(0,14,size=3)
        color = brightness-tint
        duration = 1+case%3
        y = (66-height-int(rng.integers(0,4))) if case%4<2 else int(rng.integers(0,4))
        x = 0 if case%2 == 0 else 160-width
        base = np.full((66,160,3), level, np.uint8)
        panel = base.copy()
        panel[y:y+height, x:x+width] = color
        for kind in ("transient","sustained"):
            a=len(stream)
            stream.extend([base]*(26 if a==0 else 12))
            onset=len(stream)
            stream.extend([panel]*duration)
            stop=len(stream)
            stream.extend([base if kind=="transient" else panel]*13)
            scenes.append(dict(id=f"{case:02d}-{kind}", zone=[x,y,width,height],
                               start=a,onset=onset,stop=stop,end=len(stream),
                               stable="all" if kind=="transient" else "none",
                               response=None if kind=="transient" else "all"))
    i=np.arange(len(stream),dtype=float)
    meta=np.column_stack((i/30.,i+1,0*i,0*i,0*i))
    np.savez_compressed(RGB,rgb=np.stack(stream),meta=meta)
    doc=dict(fps=30,sha256=sha(RGB),scenes=scenes,seed=357931,synthetic=True)
    MANIFEST.write_text(json.dumps(doc,indent=2)+"\n",encoding="utf8")
    print(len(scenes)//2,"pairs",len(stream),"frames",sha(RGB))


def run(build):
    doc=json.loads(MANIFEST.read_text(encoding="utf8"))
    assert sha(RGB)==doc["sha256"]
    with np.load(RGB,allow_pickle=False) as d:
        frames,meta=d["rgb"],d["meta"]
    with patch.object(replay,"load_stream",return_value=(doc,frames,meta)):
        result=replay.run(ROOT/build,False)
    label=f"variants-{build}"
    report=replay.save_report(ROOT/build,result,False,label)
    print(build,report["false_flashes"],report["persistent"])


def compare():
    data={}
    from compare import load
    with np.load(RGB,allow_pickle=False) as d:
        identity=dict(sha256=sha(RGB), frame_shape=d["rgb"].shape)
    for build in ("baseline","src"):
        data[build],_=load("variants-"+build,identity)
    assert data["baseline"]["profile_sha256"]==data["src"]["profile_sha256"]
    stats={}
    for build,r in data.items():
        transient=[v for k,v in r["cases"].items() if k.endswith("-transient")]
        sustained=[v["response"] for k,v in r["cases"].items() if k.endswith("-sustained")]
        assert len(transient)==len(sustained)==24
        stats[build]=dict(transients=len(transient),with_excursion=sum(bool(c["false_flashes"]) for c in transient),
                          excursions=r["false_flashes"],persistent=r["persistent"],
                          median_peak=replay.percentile([v["peak_stable"] for v in transient],50),
                          valid_responses=sum(v["target_amplitude"]>=24 for v in sustained))
        for threshold in ("10","90"):
            latencies=[v[threshold]["source_ms"] for v in sustained if v[threshold] is not None]
            assert len(latencies)==24, "A sustained color did not elicit a response"
            stats[build]["t"+threshold+"_median_ms"]=replay.percentile(latencies,50)
            stats[build]["t"+threshold+"_p95_ms"]=replay.percentile(latencies,95)
    obj=dict(input_sha256=sha(RGB), script_sha256=sha(Path(__file__).resolve()),
             kind="Supplemental no-sleep synthetic. Times are logical elapsed stimulus time, not CPU or wire latency.",
             stats=stats)
    (DEST/"variants-summary.json").write_text(json.dumps(obj,indent=2)+"\n",encoding="utf8")
    print(stats)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=["freeze","baseline","src","paired","report"])
    mode=ap.parse_args().mode
    if mode=="freeze":
        freeze()
    elif mode=="paired":
        for build in ("baseline","src"):
            subprocess.run([sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),build],check=True)
        compare()
    elif mode=="report":
        compare()
    else:
        run(mode)
