"""Collect adapter-wide utilization out of process. Never attribute it to Ambiluz."""
from pathlib import Path
import json
import os
import subprocess
import time


def sample():
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    tool = Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"nvidia-smi.exe"
    if not tool.is_file():
        print("N/A",flush=True)
        return
    print("READY",flush=True)
    start = time.perf_counter_ns()
    for i in range(13):
        target = start + 750_000_000 + 1_500_000_000*i
        delay = target - time.perf_counter_ns()
        if delay>0:
            time.sleep(delay/1e9)
        before = time.perf_counter_ns()
        try:
            p = subprocess.run([str(tool),"--query-gpu=index,utilization.gpu","--format=csv,noheader,nounits"],
                               capture_output=True, text=True, creationflags=flags, timeout=.95, check=True)
            after = time.perf_counter_ns()
            values = {}
            for line in p.stdout.splitlines():
                index, raw = map(str.strip, line.split(","))
                if index.isdigit() and raw.isdigit() and 0 <= int(raw) <= 100:
                    values[index]=int(raw)
            if values:
                print(json.dumps([before,after,values]), flush=True)
        except (ValueError, OSError, subprocess.SubprocessError):
            pass


if __name__=="__main__":
    sample()
