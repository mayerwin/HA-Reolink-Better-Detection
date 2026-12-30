"""The painted areas: where on each picture a person or vehicle counts. They are painted in Home Assistant (Camera detection, Settings), which keeps them with their
history (/config/cctv_areas, in its own backup) and sends them over MQTT:
  cctv-trigger/<camera>/area         from Home Assistant, kept by the broker: {"cols", "rows", "grid"}, grid = one long string row by row, "1" = watched
  cctv-trigger/<camera>/area/in-use  from trigger.py, kept by the broker: the same, what the detection really uses now
trigger.py keeps a copy in DATA/areas for a start without Home Assistant. The files in HOUSE/areas/ are only the start values of a new installation.
pictures.py writes the same area to the Reolink camera, so that Reolink's own detection (failsafe, its own messages) follows."""
import json, os
import core, house

VEH_CAMS = set(house.having("reolink_vehicles"))


def flat(cam):
    a = core.AREA[cam]
    return {"cols": a["cols"], "rows": a["rows"], "grid": "".join(a["grid"])}


def good(cam, d):
    """An area for this camera, not a wrong size and not a camera that watches nothing."""
    a = core.AREA[cam]
    return (d["cols"], d["rows"]) == (a["cols"], a["rows"]) and len(d["grid"]) == a["cols"] * a["rows"] and set(d["grid"]) <= {"0", "1"} and "1" in d["grid"]


def use(cam, d):
    """Use this area from now on. True if it is another one than before."""
    if not good(cam, d):
        raise ValueError("not an area of this camera")
    if d["grid"] == flat(cam)["grid"]:
        return False
    c = d["cols"]
    core.AREA[cam] = {"cols": c, "rows": d["rows"], "grid": [d["grid"][i:i + c] for i in range(0, len(d["grid"]), c)]}
    return True


def save(folder, cam):
    os.makedirs(folder, exist_ok=True)
    with open(f"{folder}/{cam}.new", "w") as f:
        json.dump(flat(cam), f)
    os.replace(f"{folder}/{cam}.new", f"{folder}/{cam}.json")


def load(folder, log):
    for cam in core.CAMS:
        try:
            use(cam, json.load(open(f"{folder}/{cam}.json")))
        except FileNotFoundError:
            pass
        except Exception as x:
            log(cam, "saved area not usable, start values taken:", type(x).__name__)


# ---------------------------------------------------------------- the copy in the Reolink camera
def wanted(cam, grid):
    veh = cam in VEH_CAMS
    return {"people": grid, "motion": grid, "vehicle": grid if veh else "0" * len(grid), "vehicle detection": int(veh)}


def held(cam, r):
    ch = house.CHANNEL[cam]
    ai = lambda t: r.call("GetAiAlarm", {"channel": ch, "ai_type": t})["AiAlarm"]["scope"]["area"]
    return {"people": ai("people"), "vehicle": ai("vehicle"), "motion": r.call("GetMdAlarm", {"channel": ch})["MdAlarm"]["scope"]["table"],
            "vehicle detection": r.call("GetAiCfg", {"channel": ch})["AiDetectType"].get("vehicle")}


def differs(cam, grid, r):
    have = held(cam, r)
    return [k for k, v in wanted(cam, grid).items() if have[k] != v]


def camera(cam, d, write=False):
    """Compare the camera's own areas with d; with write, put them there first. Returns what is still different (nothing = the same)."""
    from guardian import Reolink
    if not good(cam, d):
        raise ValueError("not an area of this camera")
    w, ch = wanted(cam, d["grid"]), house.CHANNEL[cam]
    size = {"cols": d["cols"], "rows": d["rows"]}
    with Reolink(house.HOSTS[cam]) as r:
        for k in differs(cam, d["grid"], r) if write else ():
            if k == "motion":
                r.call("SetMdAlarm", {"MdAlarm": {"channel": ch, "scope": {**size, "table": w[k]}}})
            elif k == "vehicle detection":
                r.call("SetAiCfg", {"channel": ch, "AiDetectType": {**r.call("GetAiCfg", {"channel": ch})["AiDetectType"], "vehicle": w[k]}})
            else:
                r.call("SetAiAlarm", {"AiAlarm": {"channel": ch, "ai_type": k, "scope": {**size, "area": w[k]}}})
        return differs(cam, d["grid"], r)
