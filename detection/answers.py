"""Answers for the panel in Home Assistant (ha/custom_components/cctv_detection), read from trigger.py's files. Runs in pictures.py, only when asked."""
import json, os
from house import CAMS

SNAPS, LOGS = os.environ.get("SNAPS", "/snaps"), os.environ.get("LOGS", "/logs")
STEP = 600


def tail(path, size):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - size))
            lines = f.read().split(b"\n")
        for l in lines[1 if n > size else 0:]:
            try:
                yield json.loads(l)
            except ValueError:
                pass
    except OSError:
        pass


def visits(data, n=80):
    """Newest first: every visit announced to the phone, and older ones from the detection log (its pictures are kept 3 days)."""
    who = {r["id"]: r for r in tail(f"{data}/who.jsonl", 200_000)}
    ev = [e for e in tail(f"{data}/events.jsonl", 400_000) if not e.get("test")]
    out = [{"id": e["id"], "cam": e["cam"], "kind": e["kind"], "t": e["t"], "score": e["score"], "boxes": e["boxes"], "late_ms": round((e["sent"] - e["t"]) * 1000), "message": True} for e in ev]
    near = {}
    for e in out:
        near.setdefault((e["cam"], e["kind"]), []).append(e["t"])
    for r in tail(f"{LOGS}/fires.jsonl", 6_000_000):
        if r["alarm"] and not any(abs(r["t"] - t) < 60 for t in near.get((r["cam"], r["kind"]), [])):
            near.setdefault((r["cam"], r["kind"]), []).append(r["t"])
            out.append({"id": f"{r['cam']}-{r['t']}-{r['kind']}", "cam": r["cam"], "kind": r["kind"], "t": r["t"], "score": r["score"], "boxes": [r["box"]], "late_ms": r.get("late_ms"), "message": False})
    out = sorted((e for e in out if os.path.exists(f"{SNAPS}/{e['id']}.raw.jpg")), key=lambda e: -e["t"])[:n]
    for e in out:
        w = who.get(e["id"])
        e["who"], e["like"] = (w["who"], w["like"]) if w else (None, None)
    return out


def seen(cam, data):
    """For the painted area in the panel: every visit on this camera in the log, with all its boxes, to show what another area would have changed.
    Newest first. "id" only where there is still a picture."""
    out, now = [], {}
    for r in tail(f"{LOGS}/fires.jsonl", 6_000_000):
        if r["cam"] != cam:
            continue
        g = now.get(r["kind"])
        if g is None or r["t"] - g["last"] > 60:
            g = now[r["kind"]] = {"t": r["t"], "last": r["t"], "kind": r["kind"], "boxes": [], "id": None}
            out.append(g)
        g["last"] = r["t"]
        g["boxes"].append([round(v, 3) for v in r["box"]])
        i = f"{cam}-{r['t']}-{r['kind']}"
        if g["id"] is None and os.path.exists(f"{SNAPS}/{i}.raw.jpg"):
            g["id"] = i
    return out[::-1]


def day(hours=24):
    """Per 10 minutes: share of pictures judged and looked at per camera, processor, NPU, memory."""
    per, al = {}, []
    for r in tail(f"{LOGS}/stats.jsonl", 3_000_000):
        if r["cam"] == "all":
            if "cpu_s" in r:
                al.append(r)
        else:
            s = per.setdefault(r["t"] // STEP * STEP, {}).setdefault(r["cam"], [0, 0, 0, 0])
            for i, k in enumerate(("frames", "awake", "big", "dropped")):
                s[i] += r.get(k, 0)
    if not al:
        return {}
    t1 = al[-1]["t"] // STEP * STEP
    T = list(range(t1 - hours * 3600, t1, STEP))
    load = {}
    for a, b in zip(al, al[1:]):
        dt = b["t"] - a["t"]
        if 0 < dt <= 120 and b["cpu_s"] >= a["cpu_s"] and b.get("npu_busy_s", 0) >= a.get("npu_busy_s", 0):
            load.setdefault(b["t"] // STEP * STEP, []).append(((b["cpu_s"] - a["cpu_s"]) / dt, (b["npu_busy_s"] - a["npu_busy_s"]) / dt * 100 if "npu_busy_s" in a and "npu_busy_s" in b else None, b["mem_mb"]))
    mean = lambda t, i, n: round(sum(x[i] for x in load[t]) / len(load[t]), n) if t in load and all(x[i] is not None for x in load[t]) else None
    full = 5 * STEP  # 5 pictures a second
    get = lambda t, c, i: per.get(t, {}).get(c, [0] * 4)[i]
    return {"t": T, "step": STEP, "cpu": [mean(t, 0, 3) for t in T], "npu": [mean(t, 1, 1) for t in T], "mem": al[-1]["mem_mb"], "last": al[-1]["t"],
            "cams": {c: {"seen": [round(min(1, get(t, c, 0) / full), 3) for t in T], "awake": [round(get(t, c, 1) / max(1, get(t, c, 0)), 3) for t in T], "big": sum(get(t, c, 2) for t in T), "dropped": sum(get(t, c, 3) for t in T)} for c in CAMS}}
