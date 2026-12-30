"""Writes the settings of a house (HOUSE/house.json, explained in house.py, and HOUSE/areas/) from what the Reolink recorder and cameras say about themselves.
Only reads from them.   python setup.py ADDRESS [ADDRESS ...] [--vehicles NAME,NAME] [--faces NAME,NAME] [--force]     (login: REOLINK_USER, REOLINK_PASSWORD)

  ADDRESS     a camera, or a recorder: then all of its cameras are taken
  --vehicles  cameras on which driving vehicles count too (default: none; each costs a little more)
  --faces     cameras near enough to people to look for faces, in the big stream; needs the face models (README)
  --force     replace settings that are there. Without it nothing is overwritten
  --again     other addresses than last time: cameras that stay keep what was added to their settings by hand

The painted area of every camera starts as the one the camera itself uses for motion, so what was excluded there stays excluded. What this cannot know is left out, and
the rules that need it do not run: the height of a standing person per place, the place of the clock, the learned cat check."""
import argparse, json, os, re, sys

COMMANDS = ("GetDevInfo", "GetChannelstatus", "GetDevName", "GetEnc", "GetMdAlarm")  # all of them only read


def pair(s):
    """A size of a stream: "3840*2160" or [w, h]."""
    w, h = (int(x) for x in (re.findall(r"\d+", s) if isinstance(s, str) else s))
    return [w, h]


def size(stream):
    return pair(stream["size"]) if stream.get("size") else [int(stream["width"]), int(stream["height"])]


def plain(name, taken):
    """A camera's name as sensors have it: only a to z, and no name twice."""
    base = re.sub("[^a-z]", "", name.lower()) or "camera"
    if base not in taken:
        return base
    return next(n for c in "bcdefghijklmnopqrstuvwxyz" if (n := base + c) not in taken)


def cameras(address, session):
    """[(name, channel, small size, big size, area)] of one address. session = guardian.Reolink or a stand-in."""
    out = []
    with session(address) as r:
        n = r.call("GetDevInfo", {})["DevInfo"].get("channelNum", 1)
        if n > 1:
            found = [(s["channel"], s.get("name") or f"camera {s['channel'] + 1}") for s in r.call("GetChannelstatus", {})["status"] if s.get("online")]
        else:
            found = [(0, r.call("GetDevName", {"channel": 0})["DevName"]["name"])]
        for ch, name in found:
            try:
                e = r.call("GetEnc", {"channel": ch, "action": 0})["Enc"]
                small, big = size(e["subStream"]), size(e["mainStream"])
            except (RuntimeError, KeyError, ValueError) as x:
                print(f"{address} channel {ch} ({name}): left out, its streams are not known ({type(x).__name__})", file=sys.stderr)
                continue
            area = None
            try:
                s = r.call("GetMdAlarm", {"channel": ch})["MdAlarm"]["scope"]
                t, c = s["table"], s["cols"]
                if len(t) == c * s["rows"] and "1" in t and not set(t) - {"0", "1"}:
                    area = {"cols": c, "rows": s["rows"], "grid": [t[i:i + c] for i in range(0, len(t), c)]}
            except (RuntimeError, KeyError, TypeError):
                pass  # an older camera: everything counts
            out.append((name, ch, small, big, area))
    return out


def house(addresses, vehicles=(), faces=(), session=None):
    if session is None:
        from guardian import Reolink as session
    cams, areas = {}, {}
    for a in addresses:
        for name, ch, small, big, area in cameras(a, session):
            n = plain(name, cams)
            cams[n] = {"host": a, **({"channel": ch} if ch else {}), "small": small, "big": big, **({"vehicles": True} if n in vehicles else {}), **({"faces": True} if n in faces else {})}
            if area:
                areas[n] = area
    for n in {*vehicles, *faces} - set(cams):
        raise SystemExit(f"there is no camera {n}; there are: {', '.join(cams)}")
    return {"cameras": cams}, areas


def merge(old, new):
    """New settings; a camera that was there already keeps what is not known to the camera itself."""
    was = {(c["host"], c.get("channel", 0)): (n, c) for n, c in old["cameras"].items()}
    out = {}
    for n, c in new["cameras"].items():
        name, before = was.get((c["host"], c.get("channel", 0)), (n, {}))
        out[name if name not in out else n] = {**before, **c}
    return {**old, "cameras": out}


def choose(folder, vehicles=None, faces=None):
    """Vehicles and faces on these cameras only (None: as it is). Returns the names that no camera has."""
    with open(f"{folder}/house.json", encoding="utf-8") as f:
        h = json.load(f)
    before = json.dumps(h)
    for key, names in (("vehicles", vehicles), ("faces", faces)):
        for n, c in h["cameras"].items() if names is not None else ():
            c.pop(key, None)
            if n in names:
                c[key] = True
    if json.dumps(h) != before:
        write(folder, h, {})
    return sorted({*(vehicles or ()), *(faces or ())} - set(h["cameras"]))


def write(folder, h, areas):
    os.makedirs(f"{folder}/areas", exist_ok=True)
    for n, a in areas.items():
        with open(f"{folder}/areas/{n}.json", "w", encoding="utf-8") as f:
            json.dump(a, f)
    with open(f"{folder}/house.json.new", "w", encoding="utf-8") as f:
        more = "".join(f" {json.dumps(k)}: {json.dumps(v)},\n" for k, v in h.items() if k != "cameras")
        f.write("{\n" + more + ' "cameras": {\n' + ",\n".join(f"  {json.dumps(n)}: {json.dumps(c)}" for n, c in h["cameras"].items()) + "\n }\n}\n")
    os.replace(f"{folder}/house.json.new", f"{folder}/house.json")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("address", nargs="+")
    names = lambda s: [plain(x, ()) for x in s.split(",") if x.strip()]
    p.add_argument("--vehicles", type=names, default=[])
    p.add_argument("--faces", type=names, default=[])
    p.add_argument("--force", action="store_true")
    p.add_argument("--again", action="store_true")
    a = p.parse_args()
    folder = os.environ.get("HOUSE", "/house")
    if os.path.exists(f"{folder}/house.json") and not a.force and not a.again:
        raise SystemExit(f"{folder}/house.json is there already. --force replaces it.")
    # guardian.py loads house.py, which wants settings: an empty house for the moment
    os.makedirs(folder, exist_ok=True)
    if not os.path.exists(f"{folder}/house.json"):
        write(folder, {"cameras": {}}, {})
        try:
            h, areas = house(a.address, a.vehicles, a.faces)
        except BaseException:
            os.remove(f"{folder}/house.json")
            raise
    else:
        h, areas = house(a.address, a.vehicles, a.faces)
        if a.again:
            with open(f"{folder}/house.json", encoding="utf-8") as f:
                h = merge(json.load(f), h) if h["cameras"] else h
            areas = {n: x for n, x in areas.items() if n in h["cameras"] and not os.path.exists(f"{folder}/areas/{n}.json")}
    if not h["cameras"]:
        if not a.again:
            os.remove(f"{folder}/house.json")
        raise SystemExit("no camera found")
    write(folder, h, areas)
    for n, c in h["cameras"].items():
        print(f"{n}: {c['host']} channel {c.get('channel', 0)}, small {c['small'][0]} x {c['small'][1]}, big {c['big'][0]} x {c['big'][1]}, area {'from the camera' if n in areas else 'everything'}")


if __name__ == "__main__":
    main()
