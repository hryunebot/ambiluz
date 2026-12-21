"""Replay *synthetic* reduced captures only. Never open capture, hardware or user windows."""
import argparse
import gzip
import platform
import subprocess
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEST = ROOT / "measurements" / "replay"


def effective_profile(cfg):
    fields = ("power","mode","model","output_type","brightness","reverse","offset","color_order",
              "fps","short_frames_enabled","wb_r","wb_g","wb_b","sync_region","sync_smooth",
              "sync_smooth_enabled","sync_protection","sync_blackborder","sync_depth","sync_saturation",
              "sync_gamma","sync_minlevel","monitor","capture_backend","color_profiles")
    profile = {k:cfg[k] for k in fields}
    profile["brightness_limit"] = cfg["brightness_limit"] if cfg["brightness_limit"] is not None else 100
    if cfg["model"]=="custom":
        profile["custom_segments"]=cfg["custom_segments"]
    return profile


def gpu_probe():
    if sys.platform!="win32" or not (HERE/"gpu_probe.py").is_file():
        return None
    try:
        proc = subprocess.Popen([sys.executable,"-B","-X","utf8",str(HERE/"gpu_probe.py")],
                                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if proc.stdout.readline().strip()=="READY":
            return proc
        proc.wait(timeout=2)
    except (OSError,subprocess.SubprocessError):
        pass
    return None


def gpu_results(proc, epoch, elapsed):
    readings=[]
    if proc is not None:
        try:
            lines = proc.communicate(timeout=3)[0].splitlines()
            for line in lines:
                first,last,devices = json.loads(line)
                if epoch <= first <= last <= epoch+elapsed:
                    readings.append(dict(t_s=round((first-epoch)/1e9,4),
                                         query_ms=round((last-first)/1e6,3), utilization=devices))
        except (ValueError, OSError,subprocess.SubprocessError):
            pass
    return readings


def mocked(source):
    sys.path.insert(0, str(source))
    from ambiluz import __version__
    from ambiluz.config import Config
    from ambiluz.capture import ScreenCapture
    from ambiluz.device import SerialDevice
    from ambiluz.engine import Engine
    assert Path(sys.modules["ambiluz"].__file__).resolve().parent == source/"ambiluz"

    def forbidden(*args, **kwargs):
        raise AssertionError("No ports, settings writes or live screen access in replay.")
    Engine._subscribe_power_events = lambda self: None
    Engine._ensure_device = lambda self, now: None
    SerialDevice.open = ScreenCapture.start = Config.save = forbidden
    profile = source / "profile" / "config.json"
    assert profile.is_file()
    cfg = Config(str(profile))
    assert cfg["mode"] == "sync" and cfg["power"] and cfg["fps"] == 30
    assert cfg["output_type"] == "skydimo" and not cfg["short_frames_enabled"]
    engine = Engine(cfg)
    engine.capture.state = "running"
    engine.capture.screen_size = (3440, 1440)
    engine.detected_model = "SKA134"
    dev = SerialDevice("mock")
    dev.model = engine.detected_model
    dev.wait_until_ready = lambda: None
    writes = []
    dev._write_all = lambda payload: writes.append((time.perf_counter_ns(), bytes(payload)))
    engine.dev = dev
    return engine, writes, __version__


def load_stream():
    manifest = json.loads((HERE/"scenarios.json").read_text(encoding="utf8"))
    archive = HERE / "input.npz"
    assert manifest["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    with np.load(archive, allow_pickle=False) as d:
        frames, meta = d["rgb"], d["meta"]
    assert list(frames.shape) == manifest["frame_shape"] and len(frames) == len(meta)
    return manifest, frames, meta


def run(source, realtime):
    manifest, images, meta = load_stream()
    engine, writes, version = mocked(source)
    cap = engine.capture
    rows = []
    now_ns = time.perf_counter_ns
    # Only stamp the inputs and outputs of actual engine stages. No
    # substitute filter or color transform runs in the instrumentation.
    sample_zones = engine._filter_zones
    local = engine._smooth_local
    switch = engine._on_switch

    def zones(*args, **kw):
        stages["zones"] = now_ns() - epoch
        return sample_zones(*args, **kw)

    def local_guard(target, *args, **kw):
        stages["local"] = now_ns() - epoch
        stages["local_input"] = target
        return local(target, *args, **kw)

    def switch_guard(target, *args, **kw):
        stages["switch"] = now_ns() - epoch
        stages["switch_input"] = target
        return switch(target, *args, **kw)

    engine._filter_zones, engine._smooth_local, engine._on_switch = zones, local_guard, switch_guard
    probe = gpu_probe() if realtime else None
    start_cpu = time.process_time_ns()
    epoch = now_ns()
    for i, (image, (t, seq, focus, full, missing)) in enumerate(zip(images, meta)):
        target = epoch + round(t*1e9)
        dt = t - meta[i-1, 0] if i else 1/manifest["fps"]
        if realtime:
            wait = target - now_ns()
            if wait > 0:
                time.sleep(wait/1e9)
        stages = {}
        arrival = now_ns()
        if missing or seq != cap.frame_count:
            cap.last_capture_at = 0. if missing else arrival/1e9
        cap.frame_count = int(seq)
        cap.focus_serial = int(focus)
        cap.frame = None if missing else image
        cap.fullscreen = bool(full)
        sent = engine._frame(float(t+1), float(dt))
        done = now_ns()
        assert sent == 93 and len(writes) == i + 1, (i, sent, len(writes))
        submit, packet = writes[-1]
        assert packet[:6] == b"Ada\x00\x00\x5d" and len(packet) == 285
        rows.append((arrival-epoch, submit-epoch, done-epoch, packet, engine._blink_zones,
                     engine._blink_mode, engine._step, engine.active_sync_region, engine.border_crop,
                     engine.auto_view.get("aspect"), {k:v for k,v in engine.diag.items() if type(v) is int},
                     stages, engine._sync_prev, getattr(getattr(engine, "metrics", None), "submit_ms", None)))
    elapsed = now_ns()-epoch
    cpu = time.process_time_ns()-start_cpu
    engine.bench_gpu = gpu_results(probe,epoch,elapsed)
    wire = np.frombuffer(b"".join(r[3][6:] for r in rows), np.uint8).reshape(len(rows),93,3).astype(np.int16)
    return manifest, meta, engine, rows, wire, version, elapsed, cpu


def brief(result):
    manifest, meta, engine, rows, wire, version, elapsed, cpu = result
    print(version, len(rows), "frames", "CPU", round(cpu/1e6,1), "ms")
    side = engine.layout.side[engine.layout.perm]
    for case in manifest["scenes"]:
        a,b = case["onset"],case["end"]
        mask = side==2 if case["stable"]=="right" else side>=0
        diff = np.abs(wire[a:b,mask]-wire[a-1,mask]).max(axis=2)
        print(case['id'], 'peak', diff.max(), 'LEDs>=24', int((diff>=24).sum(axis=1).max()), 'ticks', int((diff>=24).any(axis=1).sum()),
              'whole', np.abs(wire[a:b]-wire[a-1]).max(axis=(1,2))[:10].tolist() if case['response'] else '')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scores(manifest, meta, engine, rows, wire, realtime):
    L = engine.layout
    side = L.side[L.perm]
    report = {}
    for case in manifest["scenes"]:
        a, b = case["onset"], case["end"]
        stable = case["stable"]
        mask = side == 2 if stable == "right" else np.full(L.n, stable == "all")
        diff = np.abs(wire[a:b] - wire[a-1]).max(axis=2)
        diff[:, ~mask] = 0
        changed = diff >= 24
        stable_span = (diff <= 8).all(axis=1)
        same_side = side[1:] == side[:-1]
        hot = (changed[:, 1:] & changed[:, :-1] & same_side).any(axis=1)
        result = dict(stable_area=stable, peak_stable=int(diff.max()) if mask.any() else None,
                      peak_zones_over_threshold=int(changed.sum(axis=1).max()),
                      false_flashes=[], persistent=[], response=None)
        start = None
        for j, seen in enumerate(hot):
            if seen and start is None:
                start = j
            if start is not None and (stable_span[j] or j == len(hot)-1):
                affected = np.flatnonzero(changed[start:j+1].any(axis=0)).tolist()
                event = dict(first=a+start, recovery=a+j if stable_span[j] else None,
                             ticks_over=int(hot[start:j+1].sum()), wire_ids=affected, peak=int(diff[start:j+1].max()))
                group = "false_flashes" if stable_span[j] and j-start <= 10 else "persistent"
                result[group].append(event)
                start = None
        if case["response"]:
            subset = side == 0 if case["response"] == "left" else np.ones(L.n, bool)
            src = wire[a-1, subset]
            dest = wire[b-1, subset]
            scale = np.abs(dest-src).sum()
            distances = np.abs(wire[a:b, subset] - dest).sum(axis=(1, 2))
            response = dict(area=case["response"], target_amplitude=int(np.abs(dest-src).max()))
            for pct in (10, 90):
                ids = np.flatnonzero(distances <= (1.-pct/100)*scale)
                if not scale or not len(ids):
                    response[str(pct)] = None
                    continue
                k = a + int(ids[0])
                response[str(pct)] = dict(index=k, source_ms=round(float(meta[k,0]-meta[a,0])*1000, 3),
                                        arrival_to_submit_ms=round((rows[k][1]-rows[a][0])/1e6, 4) if realtime else None)
            result.update(response=response)
        if "formats" in case:
            result["formats"] = []
            for i, (offset, label) in enumerate(case["formats"]):
                limit = case["formats"][i+1][0] if i+1 < len(case["formats"]) else b
                lag = next((j - offset for j in range(offset,limit) if rows[j][9] == label), None)
                result["formats"].append(dict(label=label, ticks=lag, final=rows[limit-1][9]))
        report[case["id"]] = result
    return report


def percentile(arr, p):
    return round(float(np.percentile(arr, p)), 5)


def metrics(frames, elapsed, cpu_ns, fps=30):
    # Exclude the explicitly injected stall from cadence only. Include its
    # processing time in delivery latency. A timer overrun elsewhere counts.
    arrival, submit, done, source = np.array(frames,dtype=np.float64).T
    interval = np.diff(submit)
    good = np.diff(source) < 1.5e3/fps
    regular = interval[good]
    jitter = np.abs(regular-1000/fps)
    latency = submit-arrival
    return dict(submit_median_ms=percentile(latency,50), submit_p95_ms=percentile(latency,95),
                end_p95_ms=percentile(done-arrival,95),
                wakeup_p95_ms=percentile(np.abs(arrival-source),95),
                steady_fps=round(float(1000/regular.mean()),4),
                regular_intervals=int(good.sum()), long_intervals=int((regular>1.5e3/fps).sum()),
                jitter_p95_ms=percentile(jitter,95), jitter_max_ms=round(float(jitter.max()),5),
                seconds=round(elapsed/1e9,5), cpu_s=round(cpu_ns/1e9,6),
                cpu_percent_one_core=round(100*cpu_ns/elapsed,4),
                cpu_percent_system=round(100*cpu_ns/elapsed/max(1,os.cpu_count() or 1),4),
                gpu_percent=None, gpu_reason="CPU replay. No GPU capture or renderer.")


def f32_hex(array):
    return None if array is None else np.asarray(array, dtype="<f4").tobytes().hex()


def write_trace(path, manifest, meta, engine, rows, wire):
    # Serialize *after* timing stops. No file I/O in the measured loop.
    prev = None
    names = {i: c["id"] for c in manifest["scenes"] for i in range(c["start"],c["end"])}
    with gzip.open(path,"wt",encoding="utf8",compresslevel=6) as fp:
        for i, row in enumerate(rows):
            a,s,d,packet,zones,mode,step,area,crop,aspect,diag,marks,sync,live_ms = row
            t,seq,focus,full,missing = meta[i]
            changes = None
            if zones is not None:
                rgb = np.frombuffer(zones, "<f4").reshape(-1,3)[engine.layout.perm]
                if prev is not None:
                    changes = np.flatnonzero((np.abs(rgb-prev) >= 1.).any(axis=1)).tolist()
                prev = rgb
            affected = None if not i else np.flatnonzero((wire[i]!=wire[i-1]).any(axis=1)).tolist()
            counters = {k:v-(rows[i-1][10].get(k,0) if i else 0) for k,v in diag.items()
                        if k not in ("max_gap_ms",) and not k.startswith("last_")}
            frame = dict(index=i, scene=names[i], scheduled_s=float(t), capture_id=int(seq),
                         fresh=not bool(missing) and (not i or int(seq)!=int(meta[i-1,1])),
                         focus_id=int(focus), fullscreen=bool(full), missing=bool(missing),
                         arrival_ns=a, zones_ns=marks.get("zones"), local_ns=marks.get("local"),
                         focus_filter_ns=marks.get("switch"), submit_ns=s, end_ns=d,
                         mode=mode, filter_step=step, area=area, crop=crop, aspect=aspect,
                         live_engine_submit_ms=live_ms,
                         delta_counters={k:v for k,v in counters.items() if v},
                         changed_zones_wire_ids=changes, changed_output_wire_ids=affected,
                         zones_f32le=None if zones is None else zones.hex(), smoothed_f32le=f32_hex(sync),
                         local_input_f32le=f32_hex(marks.get("local_input")),
                         focus_input_f32le=f32_hex(marks.get("switch_input")), packet_hex=packet.hex())
            fp.write(json.dumps(frame,separators=(",",":"),default=lambda o:o.item())+"\n")


def save_report(source, result, realtime, label):
    manifest, meta, engine, rows, wire, version, elapsed, cpu = result
    out = DEST/label
    out.mkdir(exist_ok=True,parents=True)
    trace = out/"frames.jsonl.gz"
    write_trace(trace, manifest, meta, engine, rows, wire)
    cases = scores(manifest, meta, engine, rows, wire, realtime)
    timing = [[row[0]/1e6,row[1]/1e6,row[2]/1e6,float(meta[i,0])*1000] for i,row in enumerate(rows)]
    settings=effective_profile(engine.cfg)
    fingerprint=hashlib.sha256(json.dumps(settings,sort_keys=True).encode("utf8")).hexdigest()
    report = dict(build=version, source=source.name, realtime=realtime, capture="synthetic", serial="mock",
                  python=platform.python_version(), numpy=np.__version__, cpus=os.cpu_count(), platform=sys.platform,
                  measurement="30 Hz time.perf_counter_ns and process_time_ns" if realtime else "no sleep, logical clock",
                  frames=len(rows), packets=len(rows), bytes=sum(len(r[3]) for r in rows),
                  logical_at_physical_led=engine.layout.perm.tolist(),
                  side_at_physical_led=engine.layout.side[engine.layout.perm].tolist(),
                  data_sha256=manifest["sha256"], profile_sha256=fingerprint, settings=settings,
                  profile_file_sha256=sha(source/"profile"/"config.json"),
                  gpu_adapter_source="nvidia-smi whole adapter, not process", gpu_adapter=engine.bench_gpu,
                  source_sha256={p.name:sha(p) for p in sorted((source/"ambiluz").glob("*.py"))},
                  runner_sha256=sha(Path(__file__).resolve()), trace_sha256=sha(trace),
                  packet_stream_sha256=hashlib.sha256(b"".join(row[3] for row in rows)).hexdigest(),
                  cases=cases, false_flashes=sum(len(x["false_flashes"]) for x in cases.values()),
                  persistent=sum(len(x["persistent"]) for x in cases.values()),
                  metrics=metrics(timing, elapsed, cpu) if realtime else None)
    (out/"report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    print(label, report["build"], "false flashes", report["false_flashes"], "persistent", report["persistent"],
          "trace",trace.stat().st_size, "bytes",report["metrics"] or "untimed", flush=True)
    return report


def main():
    ap = argparse.ArgumentParser(description="Compare Ambiluz at the simulated pre-COM boundary.")
    ap.add_argument("build", choices=["baseline","src","paired","report"])
    ap.add_argument("--mode",choices=["debug","realtime"],default="debug")
    ap.add_argument("--label", help="Output folder under measurements/replay")
    args = ap.parse_args()
    if args.build == "paired":
        for build,mode,label in (("baseline","debug","before-debug"),("src","debug","after-debug"),
                                  ("baseline","realtime","before-1"),("src","realtime","after-1"),
                                  ("src","realtime","after-2"),("baseline","realtime","before-2")):
            subprocess.run([sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),build,
                            "--mode",mode,"--label",label],check=True)
        subprocess.run([sys.executable,"-B","-X","utf8",str(HERE/"robustness.py"),"paired"],check=True)
        subprocess.run([sys.executable,"-B","-X","utf8",str(HERE/"compare.py")],check=True)
        return
    if args.build == "report":
        subprocess.run([sys.executable,"-B","-X","utf8",str(HERE/"compare.py")],check=True)
        return
    if args.label and not args.label.replace("-","").isalnum():
        ap.error("Label must be alphanumeric with optional hyphens")
    realtime = args.mode == "realtime"
    source = ROOT / args.build
    result = run(source, realtime)
    save_report(source, result, realtime, args.label or f"{args.build}-{args.mode}")


if __name__ == "__main__":
    main()
