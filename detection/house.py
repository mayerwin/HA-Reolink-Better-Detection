"""Everything about one house, so that the programs contain nothing of it: HOUSE/house.json, and beside it areas/<camera>.json (start values of the painted areas).
Without HOUSE it is /house, else ../example. `python house.py` checks the folder.
setup.py writes both from what the recorder and the cameras say about themselves. Only what is marked * is needed: without the rest the rules that need it do not run.

house.json: {"recorder": address (or left out), "watcher": address of a watcher on another machine (or left out), "cameras": {name: {...}}}. The name (a to z) is used in every
sensor and message; the first camera is the one of the test message. Per camera, * = needed:
  host*                 address of the camera, or of the recorder it hangs on
  channel               its channel there, counted from 0 (left out: 0, a camera by itself)
  small*, big*          width and height of its two streams
  recorder_channel      its channel on the recorder, whose buzzer is then quiet too while our detection decides
  vehicles              vehicles count here (message, automations)
  reolink_vehicles      Reolink's own vehicle detection is on, so its area is painted too
  faces                 look for faces here, in the big stream (and offer the "4K all the time" switch)
  faces_from            another camera with faces: its name is taken when this one sees nobody it knows (pictures.py, Names)
  clock                 x1, y1, x2, y2 of the clock drawn on the picture (shares): changes there do not wake the detection
  person_height         a, c, lowest: a standing person whose feet are at y is a + c * y px high in the big stream, y not below lowest - 0.05. Left out: any size
                        from core.MIN_PERSON_PX counts. Best fitted on labelled people
  small_at_edge_is_doubtful  somebody small at the bottom edge is judged by the cat check more strictly (not where people sit or are half hidden there)
  peek                  up to a few squares looked at in turn while the camera sleeps, for people too far away to wake it
  vehicle_at_least      a vehicle that ends below this height of the picture is at least so many px long (big stream)
  road_line             beyond this line is the road (only with ROAD_SKIP=1)"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.environ.get("HOUSE") or next((p for p in ("/house", os.path.join(HERE, "..", "example")) if os.path.exists(f"{p}/house.json")), "/house")
with open(f"{FOLDER}/house.json", encoding="utf-8") as _f:
    HOUSE = json.load(_f)
CAMERAS = HOUSE["cameras"]
CAMS = tuple(CAMERAS)
RECORDER, WATCHER = HOUSE.get("recorder"), HOUSE.get("watcher")
WIDE_FROM = 2.2  # width / height: between the shapes of the two models, 1376 x 768 and 2048 x 768


def of(key):
    """{camera: value} for the cameras that have this setting."""
    return {c: v[key] for c, v in CAMERAS.items() if v.get(key) is not None and v[key] is not False}  # 0 is a value: a recorder channel


def having(key):
    return tuple(of(key))


HOSTS = of("host")
CHANNEL = {c: v.get("channel", 0) for c, v in CAMERAS.items()}
SMALL = {c: tuple(v) for c, v in of("small").items()}
WIDE = {c for c, (w, h) in SMALL.items() if w / h > WIDE_FROM}


def area(cam):
    """The start value of the painted area. No file: everything counts, in cells of a sixtieth of the picture's height."""
    try:
        with open(f"{FOLDER}/areas/{cam}.json", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        w, h = SMALL[cam]
        cols, rows = round(60 * w / h), 60
        return {"cols": cols, "rows": rows, "grid": ["1" * cols] * rows}


def broker(client, keep):
    """Connects a paho client to Home Assistant's broker, as the environment says (MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASSWORD)."""
    if os.environ.get("MQTT_USER"):
        client.username_pw_set(os.environ["MQTT_USER"], os.environ.get("MQTT_PASSWORD"))
    client.connect_async(os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT") or 1883), keep)


def public():
    """What Home Assistant has to know (no addresses): the panel shows these cameras."""
    v = CAMERAS
    return {"cameras": [{"name": c, "wide": c in WIDE, "small": list(SMALL[c]), "vehicles": bool(v[c].get("vehicles")), "faces": bool(v[c].get("faces"))} for c in CAMS]}


KNOWN = {"host", "channel", "small", "big", "recorder_channel", "vehicles", "reolink_vehicles", "faces", "faces_from", "clock", "person_height", "small_at_edge_is_doubtful", "peek", "vehicle_at_least", "road_line"}


def wrong():
    """What cannot be right, in words. Empty = good."""
    out = [] if CAMS else ["no cameras"]
    if RECORDER is None and having("recorder_channel"):
        out.append("recorder_channel without a recorder")
    share = lambda r: len(r) == 4 and all(0 <= x <= 1 for x in r) and r[0] < r[2] and r[1] < r[3]
    for c, v in CAMERAS.items():
        bad = lambda t: out.append(f"{c}: {t}")
        if not re.fullmatch("[a-z]+", c):
            bad("a name has only the letters a to z")
        for k in set(v) - KNOWN:
            bad(f"unknown setting {k}")
        for k in ("host", "small", "big"):
            if not v.get(k):
                bad(f"{k} is missing")
        if not isinstance(v.get("channel", 0), int):
            bad("channel must be a number")
        for k in ("small", "big"):
            if k in v and not (len(v[k]) == 2 and all(isinstance(x, int) and x > 0 for x in v[k])):
                bad(f"{k} must be width, height")
        if "clock" in v and not share(v["clock"]):
            bad("clock must be x1, y1, x2, y2 between 0 and 1")
        if not all(share(r) for r in v.get("peek", [])):
            bad("peek must be a list of x1, y1, x2, y2 between 0 and 1")
        if len(v.get("person_height", [0] * 3)) != 3:
            bad("person_height must be three numbers")
        if v.get("faces_from") and (not CAMERAS.get(v["faces_from"], {}).get("faces") or v["faces_from"] == c):
            bad("faces_from must be another camera with faces")
        try:
            a = area(c)
            if len(a["grid"]) != a["rows"] or any(len(r) != a["cols"] or set(r) - {"0", "1"} for r in a["grid"]):
                bad("areas file: the grid does not fit rows and cols")
        except (OSError, ValueError, KeyError) as x:
            bad(f"areas file: {type(x).__name__}")
    return out


if __name__ == "__main__":
    w = wrong()
    print("\n".join(w) if w else f"good: {len(CAMS)} cameras ({', '.join(CAMS)})")
    for c in CAMS:
        if not os.path.exists(f"{FOLDER}/areas/{c}.json"):
            print(f"{c}: no painted area to start with, everything counts")
    raise SystemExit(bool(w))
