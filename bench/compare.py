"""Check complete paired replays and compute the comparison from saved packet traces."""
from pathlib import Path
import gzip
import hashlib
import json
import sys
import numpy as np

# The embedded Windows runtime omits the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay import HERE, DEST, sha, percentile


def load(label, expected):
    out = DEST/label
    r = json.loads((out/"report.json").read_text(encoding="utf8"))
    trace = out/"frames.jsonl.gz"
    assert r["trace_sha256"] == sha(trace), label
    assert r["data_sha256"] == expected["sha256"]
    with gzip.open(trace, "rt", encoding="utf8") as fp:
        rows = [json.loads(x) for x in fp]
    assert len(rows)==r["frames"]==expected["frame_shape"][0]
    packets = [bytes.fromhex(x["packet_hex"]) for x in rows]
    assert all(p[:6] == b"Ada\x00\x00\x5d" and len(p) == 285 for p in packets)
    assert r["packet_stream_sha256"] == hashlib.sha256(b"".join(packets)).hexdigest()
    assert all(row["index"] == n and row["arrival_ns"]<=row["submit_ns"]<=row["end_ns"]
               for n,row in enumerate(rows))
    return r, rows


def pooled(runs):
    processing, jitter, periods, wake, end = [], [], [], [], []
    duration, cpu = 0., 0.
    for report, rows in runs:
        a, s, d = np.array([[row["arrival_ns"], row["submit_ns"], row["end_ns"]] for row in rows], float).T/1e6
        t = np.array([row["scheduled_s"] for row in rows])*1000.
        processing.extend(s-a)
        end.extend(d-a)
        wake.extend(np.abs(a-t))
        selected = np.diff(s)[np.diff(t)<50.]
        periods.extend(selected)
        jitter.extend(np.abs(selected-1000/30))
        duration += report["metrics"]["seconds"]
        cpu += report["metrics"]["cpu_s"]
    adapters={}
    for row,_ in runs:
        for sample in row["gpu_adapter"]:
            for index,value in sample["utilization"].items():
                adapters.setdefault(index,[]).append(value)
    gpu={k:dict(samples=len(v),median=percentile(v,50),p95=percentile(v,95)) for k,v in adapters.items()}
    return dict(submit_median_ms=percentile(processing, 50), submit_p95_ms=percentile(processing, 95),
                end_p95_ms=percentile(end, 95), cadence_fps=round(float(1000/np.mean(periods)),4),
                interval_jitter_p95_ms=percentile(jitter, 95), wakeup_p95_ms=percentile(wake, 95),
                over_50ms=int((np.array(periods)>50).sum()), regular_intervals=len(periods),
                cpu_percent_one_core=round(cpu/duration*100, 4),
                cpu_percent_machine=round(cpu/duration*100/report["cpus"],4),
                rows=len(processing), cpu_s=cpu, wall_seconds=round(duration,5), gpu_process_percent=None, gpu_adapter=gpu)


def collect(side, dataset):
    runs = [load(f"{side}-{run}", dataset) for run in ("debug","1","2")]
    summary = runs[0][0]
    for r, trace in runs[1:]:
        for key in ("data_sha256","profile_sha256","runner_sha256","packet_stream_sha256","cpus",
                    "python","numpy","source","build","false_flashes","persistent","frames"):
            assert r[key] == summary[key], (side, key)
        for name in ("engine.py","layout.py","capture.py","device.py","desktop_dip.py","calibration.py","aspect.py",
                     "signal_filters.py","transport.py","metrics.py","color_pipeline.py","sampling.py","blink.py"):
            assert r["source_sha256"].get(name)==summary["source_sha256"].get(name), (side,name)
    result = dict(source=summary["source"], version=summary["build"],
                  frames_per_run=summary["frames"], false_flashes=summary["false_flashes"],
                  persistent=summary["persistent"], metrics=pooled(runs[1:]),
                  packet_stream_sha256=summary["packet_stream_sha256"],
                  responses={}, scenarios=summary["cases"])
    for c in dataset["scenes"]:
        if not c["response"]:
            continue
        name = c["id"]
        event = {}
        for key in ("10","90"):
            responses = [r["cases"][name]["response"][key] for r,_ in runs[1:]]
            if any(x is None for x in responses):
                event["t"+key] = None
                continue
            ms = [x["arrival_to_submit_ms"] for x in responses]
            event["t"+key] = dict(script_ms=responses[0]["source_ms"], measured_ms=ms, median_ms=percentile(ms,50))
        result["responses"][name] = event
    return result, summary, runs[0][1]


def outputs(rows):
    return np.stack([np.frombuffer(bytes.fromhex(row["packet_hex"])[6:], np.uint8).reshape(-1,3)
                     for row in rows]).astype(np.int16)


def compare():
    ds = json.loads((HERE/"scenarios.json").read_text(encoding="utf8"))
    assert ds["sha256"] == sha(HERE/"input.npz")
    old,r0,a = collect("before",ds)
    new,r1,b = collect("after",ds)
    for key in ["profile_sha256","runner_sha256","data_sha256","logical_at_physical_led","side_at_physical_led",
                "python","numpy","cpus"]:
        assert r0[key] == r1[key], key
    w0,w1 = outputs(a),outputs(b)
    terminal = {case["id"]:int(np.max(np.abs(w0[case["end"]-1]-w1[case["end"]-1]))) for case in ds["scenes"]}
    tab = next(c for c in ds["scenes"] if c["id"]=="tab_18_of_21")
    i = tab["onset"]
    physical = np.array(r0["logical_at_physical_led"])
    sides = np.array(r0["side_at_physical_led"])
    left = sides==0
    v = np.frombuffer(bytes.fromhex(a[i]["zones_f32le"]),"<f4").reshape(-1,3)[physical]
    tab_info = {"first":i, "last":tab["stop"]-1, "input_zero_left":int((v[left].max(axis=1)<=5).sum()),
                "left_leds":int(left.sum())}
    for name,w in (("before",w0),("after",w1)):
        tab_info[name+"_zero_left"]=int((w[i:tab["stop"],left].max(axis=2)<=5).sum(axis=1).max())
    summary = dict(protocol="offline CPU only, synthetic RGB, mocked serial write, ABBA at 30 Hz",
                   before=old, after=new, profile_sha256=r0["profile_sha256"],
                   data_sha256=ds["sha256"], runner_sha256=r0["runner_sha256"],
                   terminal_max_delta=terminal, example=tab_info)
    (DEST/"comparison.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    lines = ["# Повтор одинаковых синтетических кадров",
             "", f"Сравниваются {old['version']} и {new['version']}. Один прогон охватывает {len(ds['scenes'])} сценариев "
             f"и {len(a)} кадра. Движок передал имитатору COM {format(r0['bytes'], ',').replace(',', ' ')} байт.",
             "В каждой версии контрольный прогон без ожидания и два прогона в реальном времени дали побайтно одинаковые пакеты. "
             "Порядок замеров — старая, новая, новая, старая. Каждая строка времени относится к программной обработке. "
             "Источник выдаёт уже уменьшенное изображение, а измерение до отправки заканчивается на входе в замену _write_all. "
             "Время захвата Windows, драйвера, передачи по кабелю и отклика диодов здесь не измерялось.",
             "", "| Метрика | До | После |", "|---|---:|---:|"]
    def metric(title,key):
        lines.append(f"| {title} | {old['metrics'][key]} | {new['metrics'][key]} |")
    for title,key in [
            ("До вызова записи, медиана, мс","submit_median_ms"), ("До вызова записи, p95, мс","submit_p95_ms"),
            ("Весь шаг движка, p95, мс","end_p95_ms"), ("Частота отправки при целевых 30 Гц","cadence_fps"),
            ("Модуль ошибки интервала отправки, p95, мс","interval_jitter_p95_ms"),
            ("Незапланированные интервалы дольше 50 мс","over_50ms"),
            ("Нагрузка процесса в долях одного ядра, %","cpu_percent_one_core"),
            (f"Нагрузка процесса по {r0['cpus']} логическим процессорам, %","cpu_percent_machine")]:
        metric(title,key)
    def gpu_text(report):
        vals = report["metrics"]["gpu_adapter"]
        return ", ".join(f"GPU {k} · {v['median']} / {v['p95']} ({v['samples']})" for k,v in vals.items()) or "н/д"
    lines += ["| GPU процесса | н/п | н/п |",
              f"| Весь адаптер, медиана / p95 в % (отсчёты) | {gpu_text(old)} | {gpu_text(new)} |",
              f"| Нежелательные вспышки за серию | {old['false_flashes']} | {new['false_flashes']} |",
              f"| Долгие отклонения за серию | {old['persistent']} | {new['persistent']} |",
              "", "Время рассчитано по двум сериям каждой версии. CPU включает сбор трассы в памяти. "
              "Рендеринг и захват на видеокарте здесь отсутствуют. Показания nvidia-smi отражают всю систему, включая другие приложения. Их нельзя приписывать Ambiluz. Указанная частота отражает заданный темп источника. "
              "Единственный запрограммированный пропуск 120 мс исключён только из статистики интервалов. "
              "Все остальные паузы учтены.", "", "## Реакция на настоящее изменение",
              "", "Для каждого перехода указана медиана двух замеров от подачи изменившегося кадра до первого пакета, "
              "который прошёл 10% или 90% пути по суммарной абсолютной разнице каналов до конечного цвета. "
              "В последней колонке приведена максимальная разница между конечными пакетами двух версий.",
              "", "| Сценарий | До 10%, мс | После 10%, мс | До 90%, мс | После 90%, мс | Конечная разница |",
              "|---|---:|---:|---:|---:|"]
    for name,row in old["responses"].items():
        vals = [f"{report['responses'][name][level]['median_ms']:.2f}" if report["responses"][name][level] else "н/д"
                for level in ("t10","t90") for report in (old,new)]
        lines.append("| "+name+" | "+" | ".join(vals)+f" | {terminal[name]} |")
    lines += ["", "## Нежелательные изменения", "",
              "За вспышку принят краткий скачок на 24 и более единиц хотя бы одного канала у двух соседних диодов одной стороны. "
              "Отсчёт идёт от последнего кадра перед событием. Для завершения эпизода вся проверяемая область должна вернуться "
              "в пределы 8 единиц за 10 тактов. Более долгие отклонения учитываются отдельно. "
              "Для прокрутки слева и закрытия виртуальной машины проверяется правая сторона. "
              "Для всплывающих элементов проверяется весь периметр по предположению, что краткий элемент интерфейса не должен подсвечивать стену. "
              "Это критерий сравнения сценариев, а не диагноз физических неисправностей.", "",
              "| Сценарий | Область | Пик до | Пик после | Вспышек до | Вспышек после |","|---|---|---:|---:|---:|---:|"]
    for name,c0 in old["scenarios"].items():
        c1 = new["scenarios"][name]
        if c0["stable_area"] == "none":
            continue
        area="справа" if c0["stable_area"]=="right" else "вся"
        lines.append(f"| {name} | {area} | {c0['peak_stable']} | {c1['peak_stable']} | {len(c0['false_flashes'])} | {len(c1['false_flashes'])} |")
    lines += ["", "## Смена вкладки и формата", "",
              f"В кадрах {i}–{tab_info['last']} модель перерисовки вкладки длиной 157 мс даёт "
              f"{tab_info['input_zero_left']} тёмных зон слева из {tab_info['left_leds']}. По пакетам до COM потемнели "
              f"{tab_info['before_zero_left']} из них в старой версии и {tab_info['after_zero_left']} в новой "
              "(все каналы ≤5). При 30 Гц первое восстановленное изображение приходит через 166,7 мс. "
              "Ранее наблюдавшийся случай был подсказкой для синтетической модели. Это не запись исходного сбоя.", ""]
    for title,r in (("До",old),("После",new)):
        steps = r["scenarios"]["aspect_changes"]["formats"]
        entries = [f"{x['label']} на кадре №{x['ticks']+1}" if x['ticks'] is not None else x['label']+" не найден" for x in steps]
        lines.append(f"- {title} — "+", ".join(entries)+".")
    variants = DEST/"variants-summary.json"
    if variants.is_file() and (HERE/"variants.npz").is_file():
        info = json.loads(variants.read_text(encoding="utf8"))
        compatible = info["input_sha256"]==sha(HERE/"variants.npz")
        for version,ref in (("baseline",r0),("src",r1)):
            file = DEST/("variants-"+version)/"report.json"
            if not file.is_file():
                compatible=False
                break
            stats = json.loads(file.read_text(encoding="utf8"))
            compatible &= all(stats[k]==ref[k] for k in ("profile_sha256","runner_sha256"))
            # The replay does not import or instantiate GUI panels.
            for k in ("engine.py","layout.py","device.py","signal_filters.py","desktop_dip.py",
                      "color_pipeline.py","sampling.py","config.py","profiles.py","metrics.py",
                      "calibration.py","capture.py","transport.py","aspect.py","blink.py"):
                compatible &= stats["source_sha256"].get(k)==ref["source_sha256"].get(k)
            compatible &= stats["data_sha256"]==info["input_sha256"]
        if compatible:
            x,y=info["stats"]["baseline"],info["stats"]["src"]
            lines += ["","## Краткие баннеры и настоящие панели", "",
                      f"Ещё {x['transients']} пары событий проверены отдельно. В каждой паре первые 1–3 кадра совпадают. "
                      "В одном случае баннер исчезает, в другом панель остаётся. Варианты использовались при доработке фильтров, "
                      "поэтому это регрессионная проверка, не прогноз для незнакомых приложений. "
                      "Время рассчитано по меткам кадров без ожидания, отдельно от измерений CPU.",
                      "", "| Показатель | До | После |","|---|---:|---:|",
                      f"| Вспышек на кратких баннерах | {x['excursions']} | {y['excursions']} |",
                      f"| Медиана пиков по шкале 0–255 | {x['median_peak']} | {y['median_peak']} |",
                      f"| Настоящие панели с изменением ≥24 | {x['valid_responses']} | {y['valid_responses']} |",
                      f"| До 10% цвета, медиана в мс | {x['t10_median_ms']:.1f} | {y['t10_median_ms']:.1f} |",
                      f"| До 90% цвета, медиана в мс | {x['t90_median_ms']:.1f} | {y['t90_median_ms']:.1f} |",
                      "", "При выборе режима важно учитывать и начало реакции, и время достижения целевого цвета. "
                      "В variants-summary.json приведены также 95-е процентили."]
    lines += ["", "В подпапках before-1, before-2, after-1 и after-2 лежат исходные трассы и подробные результаты. "
              "Состав каждого поля и команды для повторения описаны в bench/README.md."]
    (DEST/"REPORT.md").write_text("\n".join(lines)+"\n",encoding="utf8")
    for report in (old,new):
        print(report["source"],"flashes",report["false_flashes"],"persistent",report["persistent"],report["metrics"])
    print("tab",tab_info,"largest terminal delta",max(terminal.values()))


if __name__ == "__main__":
    compare()
