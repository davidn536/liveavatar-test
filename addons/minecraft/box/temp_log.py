#!/usr/bin/python3 -I
"""CPU temperature log for the Beelink (David, 2026-12-31: its thermal paste may be dry; this gives a before and after).

Runs in claudebox as temp-log.service (user show), always on. It only reads sensors and never stops anything.
  - Every 2 s it reads the CPU sensor (k10temp Tctl) and the Radeon's.
  - Every 10 s it writes a row to DIR/YYYY-MM-DD.csv (Pacific date and time). Each row holds:
    - the highest and the mean CPU reading of those samples;
    - the biggest rise between two samples 2 s apart;
    - the Radeon's reading and the mean CPU clock;
    - how busy the CPU looks from inside the box;
    - which parts of the show were running.
  - Every minute it rewrites DIR/index.html (http://10.0.0.55:8090/temps/) with a summary per day and per hour.

  python3 -I temp_log.py [--dir /srv/show/app/runs/temps]      run (what the service does)
  python3 -I temp_log.py --summary [--dir ...]                   print the days' summary and the last rows
"""
import argparse, csv, html, os, re, statistics, subprocess, sys, time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
UNITS = ["show-run", "mindcraft-bot", "game-camera", "face-relay"]  # the show's parts that load the CPU
FIELDS = ["time_pt", "cpu_max_c", "cpu_mean_c", "cpu_jump_c", "gpu_c", "cpu_mhz", "cpu_busy_pct", "running"]
SAMPLE_S, ROW_S, PAGE_S, KEEP_DAYS = 2, 10, 60, 120
DAY_FILE = re.compile(r"^\d{4}-\d{2}-\d{2}\.csv$")


def sensor(name):
    """The temp1_input of the hwmon device with this name (found by name: the numbers can change at boot)."""
    for h in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            if (h / "name").read_text().strip() == name:
                return h / "temp1_input"
        except OSError:
            pass
    return None


def read_c(p):
    if p is None:
        return None
    try:
        return int(p.read_text()) / 1000
    except (OSError, ValueError):
        return None


def cpu_mhz():
    vals = []
    for f in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_cur_freq"):
        try:
            vals.append(int(f.read_text()) / 1000)
        except (OSError, ValueError):
            pass
    return round(statistics.mean(vals)) if vals else None


def cpu_times():
    """(busy, total) jiffies from /proc/stat's first line."""
    try:
        v = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
    except (OSError, ValueError):
        return None
    idle = v[3] + v[4]
    return sum(v) - idle, sum(v)


def running():
    try:
        out = subprocess.run(["systemctl", "is-active", *UNITS], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return "?"
    on = [u for u, s in zip(UNITS, out.split()) if s == "active"]
    return "+".join(on) or "-"


def write_row(d, row):
    f = d / f"{row['time_pt'][:10]}.csv"
    new = not f.exists()
    with f.open("a", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def read_days(d, days):
    """{date: [rows]} for the newest `days` day files, oldest first; numbers as floats (None when blank)."""
    out = {}
    for f in sorted(p for p in d.iterdir() if DAY_FILE.match(p.name))[-days:]:
        rows = []
        try:
            with f.open(newline="") as fh:
                for r in csv.DictReader(fh):
                    for k in FIELDS[1:-1]:
                        try:
                            r[k] = float(r[k]) if r.get(k) not in (None, "") else None
                        except ValueError:
                            r[k] = None
                    if r.get("cpu_max_c") is not None:
                        rows.append(r)
        except OSError:
            continue
        out[f.name[:10]] = rows
    return out


def stats(rows):
    if not rows:
        return None
    hot = lambda c: round(sum(1 for r in rows if r["cpu_max_c"] >= c) * ROW_S / 60, 1)
    quiet = [r["cpu_mean_c"] for r in rows if r["running"] == "-" and (r["cpu_busy_pct"] or 0) < 10]
    show = [r for r in rows if "show-run" in r["running"]]
    peak = max(rows, key=lambda r: r["cpu_max_c"])
    return {"rows": len(rows), "hours": round(len(rows) * ROW_S / 3600, 1),
            "quiet_median": round(statistics.median(quiet), 1) if quiet else None,
            "show_median": round(statistics.median(r["cpu_mean_c"] for r in show), 1) if show else None,
            "show_minutes": round(len(show) * ROW_S / 60),
            "peak": peak["cpu_max_c"], "peak_at": peak["time_pt"][11:16], "peak_running": peak["running"],
            "min80": hot(80), "min85": hot(85), "jump": max(r["cpu_jump_c"] or 0 for r in rows),
            "gpu_peak": max((r["gpu_c"] or 0 for r in rows), default=0)}


def fmt(v, unit=" °C"):
    return "–" if v is None else f"{v:g}{unit}"


def write_page(d):
    days = read_days(d, 30)
    day_rows = []
    for day, rows in reversed(list(days.items())):
        s = stats(rows)
        if s:
            day_rows.append(f"<tr><td>{day}</td><td>{s['hours']} h</td><td>{fmt(s['quiet_median'])}</td>"
                            f"<td>{fmt(s['show_median'])} ({s['show_minutes']} min)</td>"
                            f"<td><b>{fmt(s['peak'])}</b> at {s['peak_at']} ({html.escape(s['peak_running'])})</td>"
                            f"<td>{s['min80']:g}</td><td>{s['min85']:g}</td><td>{fmt(s['jump'])}</td>"
                            f"<td>{fmt(s['gpu_peak'])}</td></tr>")
    now = datetime.now(PT)
    since = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H")
    recent = [r for rows in days.values() for r in rows if r["time_pt"][:13] >= since]
    hours = {}
    for r in recent:
        hours.setdefault(r["time_pt"][:13], []).append(r)
    hour_rows = []
    for h, rows in sorted(hours.items(), reverse=True):
        ran = sorted({u for r in rows for u in r["running"].split("+") if u not in ("-", "?", "")})
        busy = [r["cpu_busy_pct"] for r in rows if r["cpu_busy_pct"] is not None]
        hour_rows.append(f"<tr><td>{h[:10]} {h[11:13]}:00</td><td>{fmt(round(statistics.median(r['cpu_mean_c'] for r in rows), 1))}</td>"
                         f"<td>{fmt(max(r['cpu_max_c'] for r in rows))}</td>"
                         f"<td>{round(statistics.mean(busy)) if busy else '–'}%</td>"
                         f"<td>{round(sum(1 for r in rows if r['cpu_max_c'] >= 80) * ROW_S / 60, 1):g}</td>"
                         f"<td>{html.escape(', '.join(ran) or 'nothing')}</td></tr>")
    last = recent[-1] if recent else None
    now_txt = (f"Now: CPU {fmt(last['cpu_max_c'])} (highest of the last 10 s), Radeon {fmt(last['gpu_c'])}, "
               f"clock {fmt(last['cpu_mhz'], ' MHz')}, running: {html.escape(last['running'])}.") if last else "No readings yet."
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Beelink CPU temperatures</title>
<meta http-equiv="refresh" content="60">
<style>body{{font-family:system-ui,sans-serif;margin:1.5em;max-width:1100px;color:#222}}
table{{border-collapse:collapse;margin:.5em 0 1.5em}}td,th{{border:1px solid #ccc;padding:.3em .6em;text-align:left}}
th{{background:#f3f3f3}}.note{{color:#555;font-size:.92em}}</style></head><body>
<h1>Beelink CPU temperatures</h1>
<p>{now_txt} Updated {now.strftime('%Y-%m-%d %H:%M')} Pacific; the page refreshes every minute.</p>
<h2>Per day</h2>
<table><tr><th>day (Pacific)</th><th>logged</th><th>quiet, median</th><th>during a show, median</th><th>peak</th>
<th>minutes ≥ 80 °C</th><th>minutes ≥ 85 °C</th><th>biggest rise in 2 s</th><th>Radeon peak</th></tr>
{''.join(day_rows) or '<tr><td colspan=9>no readings yet</td></tr>'}</table>
<h2>Last 24 hours, per hour</h2>
<table><tr><th>hour (Pacific)</th><th>median</th><th>highest</th><th>CPU busy (seen from the box)</th>
<th>minutes ≥ 80 °C</th><th>show parts running</th></tr>
{''.join(hour_rows) or '<tr><td colspan=6>no readings yet</td></tr>'}</table>
<p class=note>
The CPU reading is the Ryzen's own control sensor (k10temp Tctl), read every 2 s. Each 10 s row keeps the highest
reading, so short spikes still show.<br>
"Quiet" counts only the times when none of the show's parts ran and the box's CPU was under 10% busy. The box can't
see the other container's load.<br>
After a repaste, compare three numbers: the quiet median, the peak during a show, and the biggest rise in 2 s. A
fast rise from a low reading points to poor contact between the chip and the cooler.<br>
The raw rows, one CSV per day, are in this folder: {' '.join(f'<a href="{x}.csv">{x}</a>' for x in reversed(list(days)))}
</p></body></html>"""
    tmp = d / ".index.html.tmp"
    tmp.write_text(page)
    os.replace(tmp, d / "index.html")


def prune(d):
    cut = (datetime.now(PT) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    for p in d.iterdir():
        if DAY_FILE.match(p.name) and p.name[:10] < cut:
            p.unlink()


def run(d):
    d.mkdir(parents=True, exist_ok=True)
    cpu_p, gpu_p = sensor("k10temp"), sensor("amdgpu")
    if cpu_p is None:
        print("no k10temp sensor found", file=sys.stderr)
    samples, prev, last_page = [], None, 0.0
    stat = cpu_times()
    next_row = time.monotonic() + ROW_S
    while True:
        c = read_c(cpu_p)
        if c is None:
            cpu_p = sensor("k10temp")
        else:
            samples.append(c)
        if time.monotonic() >= next_row:
            next_row += ROW_S
            new = cpu_times()
            busy = None
            if stat and new and new[1] > stat[1]:
                busy = round(100 * (new[0] - stat[0]) / (new[1] - stat[1]))
            stat = new
            if samples:
                seq = ([prev] if prev is not None else []) + samples
                g = read_c(gpu_p)
                if g is None:
                    gpu_p = sensor("amdgpu")
                write_row(d, {"time_pt": datetime.now(PT).strftime("%Y-%m-%dT%H:%M:%S"),
                              "cpu_max_c": max(samples), "cpu_mean_c": round(statistics.mean(samples), 1),
                              "cpu_jump_c": round(max([0.0] + [b - a for a, b in zip(seq, seq[1:])]), 1),
                              "gpu_c": g, "cpu_mhz": cpu_mhz(), "cpu_busy_pct": busy, "running": running()})
                prev, samples = samples[-1], []
        if time.time() - last_page >= PAGE_S:
            try:
                write_page(d)
                prune(d)
            except Exception as exc:  # the page is a convenience: never let it stop the log
                print(f"page: {type(exc).__name__}: {exc}", file=sys.stderr)
            last_page = time.time()
        time.sleep(SAMPLE_S)


def summary(d):
    days = read_days(d, 7)
    for day, rows in days.items():
        s = stats(rows)
        if s:
            print(f"{day}: {s['hours']} h logged; quiet median {fmt(s['quiet_median'])}, during a show "
                  f"{fmt(s['show_median'])} ({s['show_minutes']} min); peak {fmt(s['peak'])} at {s['peak_at']} "
                  f"({s['peak_running']}); {s['min80']:g} min >= 80 °C, {s['min85']:g} min >= 85 °C; "
                  f"biggest 2-s rise {fmt(s['jump'])}")
    rows = [r for rs in days.values() for r in rs][-6:]
    if rows:
        print("last rows:", ", ".join(FIELDS))
        for r in rows:
            print("  ", ", ".join(str(r[k]) for k in FIELDS))
    else:
        print("no readings yet in", d)
    print("page: http://10.0.0.55:8090/temps/")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default="/srv/show/app/runs/temps")
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    d = Path(a.dir)
    if a.summary:
        return summary(d)
    run(d)


if __name__ == "__main__":
    sys.exit(main())
