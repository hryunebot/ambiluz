"""Reproduce the reference packet streams without touching live profiles or old results."""
from pathlib import Path
from datetime import datetime
import argparse
import subprocess
import sys
import json
import shutil

ROOT = Path(__file__).resolve().parents[1]
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paired",action="store_true",help="two timed runs per version plus the banner series")
    args=ap.parse_args()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run = ROOT/"checks"/stamp
    run.mkdir(exist_ok=False,parents=True)
    for name in ("baseline","src"):
        shutil.copytree(ROOT/name/"ambiluz",run/name/"ambiluz",ignore=shutil.ignore_patterns("__pycache__"))
        (run/name/"profile").mkdir()
        shutil.copyfile(ROOT/"bench"/("frozen-"+name+".json"),run/name/"profile"/"config.json")
    shutil.copytree(ROOT/"bench",run/"bench",ignore=shutil.ignore_patterns("__pycache__"))
    def call(script, *params):
        subprocess.run([sys.executable,"-B","-X","utf8",str(run/"bench"/script),*params],cwd=run,check=True)
    if args.paired:
        call("replay.py","paired")
    else:
        for target,label in (("baseline","before-debug"),("src","after-debug")):
            call("replay.py",target,"--label",label)
    for label in ("before-debug","after-debug"):
        path=Path("measurements")/"replay"/label/"report.json"
        expected=json.loads((ROOT/path).read_text(encoding="utf8"))
        observed=json.loads((run/path).read_text(encoding="utf8"))
        for key in ("data_sha256","profile_sha256","packet_stream_sha256","frames",
                    "false_flashes","persistent","logical_at_physical_led"):
            if expected[key] != observed[key]:
                raise RuntimeError(f"{label} differs on {key}. See {run/path}")
        print(label, "OK", observed["packet_stream_sha256"])
    print("New results:", run/"measurements"/"replay")

if __name__=="__main__":
    main()
