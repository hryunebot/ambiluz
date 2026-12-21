"""Print selected events and packet bytes from the stored offline traces."""
import argparse
from pathlib import Path
import gzip
import json
import sys
import numpy as np

# The embedded Windows runtime omits the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay import HERE, DEST, sha

def ranges(ids):
    if ids is None:
        return "n/a"
    if not ids:
        return "-"
    groups = np.split(np.array(ids), np.flatnonzero(np.diff(ids) != 1)+1)
    return ",".join(str(g[0]) if len(g)==1 else f"{g[0]}-{g[-1]}" for g in groups)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    man = json.loads((HERE/"scenarios.json").read_text(encoding="utf8"))
    names = {c["id"]:c for c in man["scenes"]}
    ap.add_argument("run", help="before-debug, after-debug, before-1, after-1, before-2, after-2")
    ap.add_argument("scene", choices=list(names))
    ap.add_argument("--packet", action="store_true", help="Print each complete Ada packet, header included")
    ap.add_argument("--warmup", action="store_true", help="Include the entire leading hold")
    ap.add_argument("--led",type=int,choices=range(93),metavar="0..92",help="Physical index, starting at zero")
    args = ap.parse_args()
    if not args.run.replace("-","").isalnum():
        ap.error("Invalid run")
    out = DEST/args.run
    report = json.loads((out/"report.json").read_text(encoding="utf8"))
    assert report["trace_sha256"]==sha(out/"frames.jsonl.gz")
    assert report["data_sha256"]==man["sha256"]
    scene = names[args.scene]
    first = scene["start"] if args.warmup else scene["onset"]-1
    print(report["build"], args.scene, scene["note"])
    print("index  time(ms) seq  mode     filter     changed samples / wire   counters")
    origin = None
    with gzip.open(out/"frames.jsonl.gz","rt",encoding="utf8") as fp:
        for row in map(json.loads,fp):
            i = row["index"]
            if not first<=i<scene["end"]:
                continue
            if origin is None:
                origin = row["scheduled_s"]
            values = ""
            if args.led is not None:
                k = args.led
                p = report["logical_at_physical_led"][k]
                before = np.frombuffer(bytes.fromhex(row["zones_f32le"]),"<f4").reshape(-1,3)[p] if row["zones_f32le"] else None
                sent = bytes.fromhex(row["packet_hex"])[6+k*3:9+k*3]
                values=f" led{k}={np.round(before,1) if before is not None else '-'}->{list(sent)}"
            print(f"{i:4} {(row['scheduled_s']-origin)*1000:8.1f} {row['capture_id']:3} "
                  f"{row['mode']:8} {row['filter_step']:9} {ranges(row['changed_zones_wire_ids'])} / "
                  f"{ranges(row['changed_output_wire_ids'])} {row['delta_counters']}{values}")
            if args.packet:
                print(row["packet_hex"])


if __name__=="__main__":
    main()
