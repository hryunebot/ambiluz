"""Review the 2.0.0 late-frame and duplicate-capture regressions offline.

From the portable root:
    runtime\\python.exe -B -X utf8 bench\\review_regression.py
    runtime\\python.exe -B -X utf8 bench\\review_regression.py --before PATH_TO_2.0.0_SRC

The default reads the bundled 2.0.0 packet trace, then executes the current
source. Supplying the older portable root or its src directory also executes
that trusted source in a separate interpreter. No hardware or live captures.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import effective_profile, sha

ROOT = HERE.parent
OUT = ROOT / "measurements" / "review"
PROFILE = HERE / "frozen-src.json"
PACKET = b"Ada\x00\x00\x5d"
PROTOCOL = 1
TICK = 33
N = 93
WARM = 26
START = WARM + 2
STEP_MS = [TICK] * WARM + [TICK, 90, 90] + [TICK] * 19


def scenarios():
    # focus_tick=0 means the 33 ms frame immediately before both long steps.
    # focus_tick=2 means the very frame containing the dark panel.
    cases = {}
    for label, focus_tick, duration in [("focus_now", 2, 5), ("focus_early", 0, 5), ("once", 2, 1)]:
        for level in (0, 40):
            cases[f"late_{label}_{level}"] = dict(level=level, focus_tick=focus_tick, duration=duration)
    cases["duplicate_40_wide"] = dict(level=40, duplicate=True, duration=5)
    cases["duplicate_40_local"] = dict(level=40, duplicate=True, duration=5, local=True, base=200)
    for label, color in (("real_black",0), ("real_white",255), ("film_cut",(11,209,120))):
        cases[label] = dict(permanent=True, color=color, full=(label=="film_cut"))
    return cases


def inputs(case):
    """A frame is a 160 x 66 reduced RGB raster. No source images needed."""
    base = np.full((66,160,3), case.get("base",61), dtype=np.uint8)
    panel = base.copy()
    if case.get("permanent"):
        panel[:] = case["color"]
    elif case.get("local"):
        panel[18:51,:20] = case["level"]
    else:
        panel[:57,:80] = case["level"]
    seq, focus, t = 0, 0, 0
    for i, dt in enumerate(STEP_MS):
        j = i - START
        duplicate = case.get("duplicate",False)
        if duplicate:
            dt = TICK
        use_panel = 0 <= j < case.get("duration",len(STEP_MS))
        focus += i-WARM == case.get("focus_tick")
        fresh = not (duplicate and 1 <= j < 5)
        seq += int(fresh)
        t += dt
        yield dict(i=i,t_ms=t,dt_ms=dt,seq=seq,fresh=fresh,focus=focus,full=case.get("full",False)), panel if use_panel else base


def build_mock(src):
    # Pin the same reference settings even after a portable user edits a profile.
    # The runtime's own ..\src path comes second to the explicit source.
    sys.path.insert(0, str(src))
    from ambiluz import __version__
    from ambiluz.config import Config
    from ambiluz.capture import ScreenCapture
    from ambiluz.device import SerialDevice
    from ambiluz.engine import Engine
    if Path(sys.modules["ambiluz"].__file__).resolve().parent != src/"ambiluz":
        raise RuntimeError("Unexpected import path")

    def forbidden(*a, **kw):
        raise AssertionError("No COM, capture or settings writes in offline review")

    SerialDevice.open = ScreenCapture.start = Config.save = forbidden
    Engine._subscribe_power_events = lambda self: None
    Engine._ensure_device = lambda self, now: None
    cfg = Config(str(PROFILE))
    assert cfg["mode"]=="sync" and cfg["power"] and cfg["fps"]==30
    assert cfg["sync_protection"] and cfg["sync_smooth_enabled"] and not cfg["short_frames_enabled"]
    assert cfg["output_type"]=="skydimo" and cfg["sync_region"]=="auto"
    e = Engine(cfg)
    e.detected_model = "SKA134"
    e.capture.state = "running"
    e.capture.screen_size = (3440,1440)
    dev = SerialDevice("never-open")
    dev.model = e.detected_model
    dev.wait_until_ready = lambda: None
    writes = []
    dev._write_all = lambda packet: writes.append(bytes(packet))
    e.dev = dev
    return e, writes, __version__


def process(src):
    src=src.resolve()
    if (src/"src"/"ambiluz").is_dir():
        src=src/"src"
    if not (src/"ambiluz"/"engine.py").is_file():
        raise ValueError("Supply the root or src directory of a trusted Prism package")
    traces={}
    for name, case in scenarios().items():
        engine, writes, version = build_mock(src)
        cap=engine.capture
        trace=[]
        for row,image in inputs(case):
            cap.frame=image
            cap.frame_count=row["seq"]
            cap.focus_serial=row["focus"]
            cap.fullscreen=row["full"]
            if row["fresh"]:
                cap.last_capture_at=time.perf_counter()
            sent=engine._frame(1.+row["t_ms"]/1000., row["dt_ms"]/1000.)
            if sent!=N or len(writes)!=row["i"]+1 or len(writes[-1])!=285 or writes[-1][:6]!=PACKET:
                raise RuntimeError(f"{name} tick {row['i']}: bad packet")
            zones=engine._blink_zones
            row.update(raster_sha256=hashlib.sha256(image.tobytes()).hexdigest(),
                       mode=engine._blink_mode, filter=engine._step,
                       switches=engine.diag["switches"], held=engine.diag["held"],
                       reused=engine.diag["reused_pending"], output=writes[-1].hex(),
                       samples_f32le=zones.hex() if zones is not None else None)
            trace.append(row)
        traces[name]=trace
    source_files=("engine.py","signal_filters.py","desktop_dip.py","layout.py","device.py","config.py",
                  "sampling.py","color_pipeline.py","capture.py")
    return dict(protocol=PROTOCOL, build=version, model="SKA134", input="synthetic",
                serial="SerialDevice._write_all mock", profile_sha256=sha(PROFILE),
                settings=effective_profile(engine.cfg),
                order=engine.layout.perm.tolist(), sides=engine.layout.side[engine.layout.perm].tolist(),
                modules={p:sha(src/"ambiluz"/p) for p in source_files if (src/"ambiluz"/p).is_file()},
                traces=traces)


def dump(obj):
    return json.dumps(obj, separators=(",",":"), ensure_ascii=True).encode("ascii")


def work(src):
    # Separate Python processes ensure no module state leaks between versions.
    p=subprocess.run([sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),"--worker",str(src)],
                     stdout=subprocess.PIPE,check=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    return json.loads(gzip.decompress(p.stdout))


def analyze(doc):
    if doc["protocol"]!=PROTOCOL or doc["profile_sha256"]!=sha(PROFILE):
        raise RuntimeError("Trace and settings differ")
    side=np.array(doc["sides"])
    left=side==0
    assert int(left.sum())==21
    results={}
    for name, case in scenarios().items():
        rows=doc["traces"][name]
        assert len(rows)==len(STEP_MS)
        for row,(fields,frame) in zip(rows,inputs(case)):
            if any(row[k]!=v for k,v in fields.items()) or row["raster_sha256"]!=hashlib.sha256(frame.tobytes()).hexdigest():
                raise RuntimeError(f"Input mismatch in {name} at {row['i']}")
        packets=[bytes.fromhex(row["output"]) for row in rows]
        assert all(len(p)==285 and p[:6]==PACKET for p in packets)
        wire=np.frombuffer(b"".join(p[6:] for p in packets),np.uint8).reshape(-1,N,3).astype(np.int16)
        initial=wire[START-1]
        event=wire[START:]
        result=dict(base=initial[83].tolist(), first_led83=event[:10,83,0].tolist(),
                    final=event[-1].tolist(), focus_switches=rows[-1]["switches"],
                    reused_ticks=rows[-1]["reused"],
                    packet_sha256=hashlib.sha256(b"".join(packets)).hexdigest())
        if case.get("permanent"):
            amplitude=np.abs(event[-1]-initial).sum()
            dist=np.abs(event-event[-1]).sum(axis=(1,2))
            indices=np.flatnonzero(dist<=.1*amplitude)
            if amplitude==0 or not len(indices):
                raise RuntimeError(f"No response to {name}")
            k=int(indices[0])
            result.update(t90_tick=k, t90_ms=rows[START+k]["t_ms"]-rows[START]["t_ms"])
        else:
            delta=np.abs(event-initial).max(axis=2)
            hot=delta>=24
            adjacent=(hot[:,1:] & hot[:,:-1] & (side[1:]==side[:-1])).any(axis=1)
            starts=np.flatnonzero(adjacent & ~np.r_[False,adjacent[:-1]])
            sample=rows[START]["samples_f32le"]
            if sample is None:
                covered=None
            else:
                raw=np.frombuffer(bytes.fromhex(sample),"<f4").reshape(N,3)[doc["order"]]
                covered=int((raw[left].max(axis=1)<=case["level"]+.1).sum())
            result.update(events=int(len(starts)), first_hot_tick=int(starts[0]) if len(starts) else None,
                          outlying_ticks=int(adjacent.sum()), peak=int(delta.max()), peak_left=int(delta[:,left].max()),
                          left_leds_over=int(hot[:,left].sum(axis=1).max()), input_left_fully_covered=covered,
                          right_peak=int(delta[:,side==2].max()), final_delta=int(delta[-1].max()))
        results[name]=result
    return results


def paired(old,new):
    if not old["build"].startswith("2.0.0+") or old["settings"]!=new["settings"] or old["order"]!=new["order"] or old["sides"]!=new["sides"]:
        raise RuntimeError("Expected 2.0.0 and matching effective calibration, model and LED order")
    left,right=analyze(old),analyze(new)
    out={}
    failures=[]
    for name,case in scenarios().items():
        before,after=left[name],right[name]
        old_final=np.array(before.pop("final"))
        new_final=np.array(after.pop("final"))
        terminal=int(np.abs(old_final-new_final).max())
        if terminal:
            failures.append(f"{name}: final reference changed by {terminal}")
        if case.get("permanent"):
            if abs(before["t90_tick"]-after["t90_tick"])>1:
                failures.append(f"{name}: t90 moved by more than one tick")
        else:
            expected=10 if case.get("local") else 18
            if before["input_left_fully_covered"]!=expected or after["input_left_fully_covered"]!=expected:
                failures.append(f"{name}: unexpected input LED geometry")
            if "focus_tick" in case and after["focus_switches"]!=1:
                failures.append(f"{name}: focus change missed")
            if after["events"] or after["final_delta"]>8:
                failures.append(f"{name}: remaining pulse or incomplete return")
        out[name]=dict(before=before,after=after,terminal_max_delta=terminal)
    totals={stage:sum(row[stage].get("events",0) for row in out.values()) for stage in ("before","after")}
    return dict(before_version=old["build"],after_version=new["build"],scenarios=out,events=totals,
                script_sha256=sha(Path(__file__).resolve()),profile_sha256=sha(PROFILE),errors=failures)


def report(comparison):
    totals=comparison["events"]
    lines=["# Два опоздания и повтор одного кадра", "",
           f"Сравнение {comparison['before_version']} и {comparison['after_version']}. "
           f"В восьми проверках кратких изменений зарегистрировано {totals['before']} отклонений до правки и {totals['after']} после.",
           "Источник — синтетические RGB-матрицы 160×66. Одинаковая настройка Auto, 93 диода, SKA134, яркость 87%, "
           "порядок RGB с разворотом. Настройки взяты из bench/frozen-src.json. Полный пакет проверяется у входа в "
           "имитацию SerialDevice._write_all. Экран, COM и физическая яркость не измерялись.", "",
           "После 26 тактов прогрева длительностью 33 мс идут такты 33, 90 и 90 мс. На втором опоздании "
           "в 90 мс приходит перерисовка левой панели или настоящая смена цвета. Остальные такты по 33 мс. "
           "Смена фокуса имитируется изменением счётчика focus_serial на входе рабочего движка. "
           "Для focus_now и once это происходит на втором опоздании, для focus_early — за такт до первого. "
           "В once тёмная область держится один кадр, в остальных случаях с задержкой — пять свежих кадров. "
           "На фоне 61 прямоугольник x=0…79, y=0…56 закрывает 18 из 21 левых зон полностью и часть ещё одной.",
           "",
           "В двух проверках duplicate все интервалы по 33 мс, фокус не меняется. Один свежий кадр с уровнем 40 "
           "повторяется ещё четыре раза без изменения номера захвата. Далее приходит исходный фон с новым номером. "
           "В wide использована та же левая панель. В local — x=0…19, y=18…50 на фоне 200.", "",
           "Отклонение начинается при скачке хотя бы одного канала минимум на 24 из 255 у двух соседних диодов одной стороны "
           "относительно кадра перед событием. Непрерывная серия таких тактов считается один раз. "
           "Проверяется весь периметр, включая момент восстановления и следующие такты. Нумерация начинается с нуля.",
           "", "| Сценарий | Пик до | Пик после | Тактов с отклонением до / после | Левых диодов ≥24 до / после | Пик справа до / после |",
           "|---|---:|---:|---:|---:|---:|"]
    for name,v in comparison["scenarios"].items():
        a,b=v["before"],v["after"]
        if "events" not in a:
            continue
        lines.append(f"| {name} | {a['peak']} | {b['peak']} | {a['outlying_ticks']} / {b['outlying_ticks']} "
                     f"| {a['left_leds_over']} / {b['left_leds_over']} | {a['right_peak']} / {b['right_peak']} |")
    lines += ["","## Обработка входа", "",
              "В строках late счётчик focus_serial изменяется ровно один раз. switches показывает, сколько "
              "переключений учёл фильтр. В строках duplicate на входе четыре повтора. Последний столбец "
              "считает, сколько раз движок вернул предыдущее значение через ветку повторного захвата.",
              "", "| Сценарий | Полностью закрытых левых зон до / после | switches до / после | reused_pending до / после |",
              "|---|---:|---:|---:|"]
    for name,v in comparison["scenarios"].items():
        a,b=v["before"],v["after"]
        if "events" in a:
            lines.append(f"| {name} | {a['input_left_fully_covered']} / {b['input_left_fully_covered']} "
                         f"| {a['focus_switches']} / {b['focus_switches']} | {a['reused_ticks']} / {b['reused_ticks']} |")
    lines += ["","## Настоящие переходы", "",
              "Включены два опоздания без смены фокуса. t90 — время от первого изменённого кадра до первой посылки, "
              "на которой суммарная абсолютная разница RGB с установившимся цветом уменьшилась минимум на 90%. "
              "Это время по заданным меткам тактов. Ноль означает ответ в том же такте. "
              "Допуск относительно прежней версии — один такт в любую сторону. Конечный цвет должен совпасть.",
              "", "| Сценарий | t90 до, мс | t90 после, мс | Разница конечных цветов |","|---|---:|---:|---:|"]
    for name,v in comparison["scenarios"].items():
        a,b=v["before"],v["after"]
        if "t90_ms" in a:
            lines.append(f"| {name} | {a['t90_ms']} | {b['t90_ms']} | {v['terminal_max_delta']} |")
    lines += ["","## Повтор из корня распакованной программы","",
              "Первая команда использует сохранённые байты 2.0.0 и выполняет текущую сборку. "
              "Второй вариант заново выполняет обе версии. Вместо пути в примере укажи доверенную распакованную 2.0.0.",
              "","~~~powershell",
              r".\runtime\python.exe -B -X utf8 bench\review_regression.py",
              r'.\runtime\python.exe -B -X utf8 bench\review_regression.py --before "C:\Prism-2.0.0\src"',
              "~~~","",
              "В before.json.gz и after.json.gz сохранены все посылки output в hex, номера захвата, признаки фокуса, "
              "времена, хеш синтетического изображения и доступные цвета зон до фильтров в samples_f32le. "
              "Для каждой зоны записаны три числа float32 little-endian в логическом порядке. Поле order переводит "
              "физические индексы в логические. Файл comparison.json содержит результаты и контрольные суммы. "
              "При нарушении допуска код возврата равен 1."]
    if comparison["errors"]:
        lines.extend(["", "## Проверки с отклонениями", ""]+["- "+err for err in comparison["errors"]])
    return "\n".join(lines)+"\n"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before",type=Path,help="trusted previous 2.0.0 src or portable directory")
    parser.add_argument("--check-only", action="store_true", help="compare with the included packet captures without rewriting the report")
    parser.add_argument("--worker",type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.worker:
        sys.stdout.buffer.write(gzip.compress(dump(process(args.worker)),mtime=0))
        return 0
    OUT.mkdir(exist_ok=True,parents=True)
    frozen=OUT/"before.json.gz"
    if args.before:
        old=work(args.before)
        if not old["build"].startswith("2.0.0+"):
            raise RuntimeError("Expected a trusted 2.0.0 source directory")
        analyze(old)
        data=gzip.compress(dump(old),mtime=0)
        if frozen.exists():
            previous=json.loads(gzip.decompress(frozen.read_bytes()))
            if analyze(previous)!=analyze(old):
                raise RuntimeError("The earlier packets differ from the supplied 2.0.0 build")
        else:
            frozen.write_bytes(data)
        print("2.0.0 computed",flush=True)
    else:
        if not frozen.is_file():
            parser.error("Run --before with an unpacked 2.0.0 first")
        old=json.loads(gzip.decompress(frozen.read_bytes()))
        print("2.0.0 frozen",flush=True)
    new=work(ROOT/"src")
    comparison=paired(old,new)
    current=OUT/"after.json.gz"
    if args.check_only:
        reference=json.loads(gzip.decompress(current.read_bytes()))
        if analyze(reference) != analyze(new):
            raise RuntimeError("Current packets differ from the bundled check")
        print("Review regression", comparison["events"], comparison["errors"])
        return int(bool(comparison["errors"]))
    current.write_bytes(gzip.compress(dump(new),mtime=0))
    comparison.update(before_sha256=sha(frozen),after_sha256=sha(current))
    (OUT/"comparison.json").write_text(json.dumps(comparison,indent=2)+"\n",encoding="utf8")
    (OUT/"REPORT.md").write_text(report(comparison),encoding="utf8")
    for name,r in comparison["scenarios"].items():
        a,b=r["before"],r["after"]
        field="peak" if "peak" in a else "t90_ms"
        print(name,field,a[field],"->",b[field], "terminal delta",r["terminal_max_delta"])
    print("events",comparison["events"],"failures",comparison["errors"])
    return int(bool(comparison["errors"]))


if __name__=="__main__":
    raise SystemExit(main())
