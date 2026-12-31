"""Everything in one container, for Docker and for the Home Assistant add-on: the integration (companion.py), setup on the first start, then the detection, the pictures and the guardian of the
cameras' own notifications and, if wanted, sirens. Each is a program of its own; one that ends is started again alone.

From the environment, or as an add-on from /data/options.json (names in small letters):
  CAMERAS        addresses of the recorder or the cameras, with spaces: on the first start and when they change, setup.py asks them and writes the settings to HOUSE
  VEHICLES, FACES   names of cameras, with commas, as setup.py printed them; looked at on every start
  REOLINK_USER, REOLINK_PASSWORD   the cameras' login
  MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASSWORD   Home Assistant's broker; as an add-on they come from Home Assistant if left out
  SIRENS         1 = keep the cameras' own sirens quiet while this detection decides. Only with the Home Assistant integration
  HA_CONFIG      Docker only: Home Assistant's settings folder, if it is on this machine; the integration is then installed there (companion.py)
  DEVICE         AUTO (NPU, else graphics chip, else processor), NPU, GPU or CPU"""
import json, os, signal, subprocess, sys, threading, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
KEYS = ("cameras", "vehicles", "faces", "reolink_user", "reolink_password", "mqtt_host", "mqtt_port", "mqtt_user", "mqtt_password", "sirens", "device")


def log(*a):
    print(time.strftime("%F %T"), *a, flush=True)


def settings(env):
    """The environment of the programs."""
    e = dict(env)
    options = e.get("OPTIONS", "/data/options.json")
    if os.path.exists(options):
        with open(options, encoding="utf-8") as f:
            o = json.load(f)
        for k in KEYS:
            v = o.get(k)
            if v not in (None, "", []):
                e[k.upper()] = " ".join(v) if isinstance(v, list) and k == "cameras" else ",".join(v) if isinstance(v, list) else str(int(v)) if isinstance(v, bool) else str(v)
        if not e.get("MQTT_HOST") and e.get("SUPERVISOR_TOKEN"):
            r = urllib.request.Request("http://supervisor/services/mqtt", headers={"Authorization": "Bearer " + e["SUPERVISOR_TOKEN"]})
            d = json.load(urllib.request.urlopen(r, timeout=10))["data"]
            e.update(MQTT_HOST=d["host"], MQTT_PORT=str(d["port"]), MQTT_USER=d.get("username") or "", MQTT_PASSWORD=d.get("password") or "")
    data = e.setdefault("DATA", "/data")
    own = "/config" if e.get("SUPERVISOR_TOKEN") and os.path.isdir("/config") else data  # as an app: the folder that people can reach (app_configs)
    e.setdefault("HOUSE", f"{own}/house")
    e.setdefault("FACE_MODELS", f"{own}/face-models")
    e.setdefault("DEVICE", "AUTO")
    e.setdefault("MODELS", "/models")
    e.setdefault("CAT_DIR", f"{e['MODELS']}/cat")
    e["PYTHONUNBUFFERED"] = "1"
    return e


def programs(e):
    d = e["DATA"]
    out = {"trigger": e, "pictures": {**e, "DATA": f"{d}/pictures", "SNAPS": f"{d}/snaps", "LOGS": d, "FACES": e["FACE_MODELS"]}}
    out["guardian"] = {**e, "SIRENS": "1" if e.get("SIRENS") == "1" else "0"}  # also there without the sirens: for "Reolink notifies too"
    return out


def first_time(e):
    """The settings of the house: asked for on the first start and when CAMERAS changed; VEHICLES and FACES as they are now."""
    import setup
    there, asked = os.path.exists(e["HOUSE"] + "/house.json"), e["HOUSE"] + "/asked.txt"
    cameras = " ".join(e.get("CAMERAS", "").replace(",", " ").split())
    if not there and not cameras:
        raise SystemExit("CAMERAS is missing: the address of the recorder, or of the cameras")
    before = open(asked, encoding="utf-8").read() if os.path.exists(asked) else None
    if not there or (cameras and before not in (None, cameras)):
        log("asking the cameras")
        done = subprocess.run([sys.executable, f"{HERE}/setup.py", *cameras.split(), *(["--again"] if there else [])], env=e).returncode == 0
        if not done and not there:
            raise SystemExit("the cameras could not be asked: are the address, the user and the password right?")
        if done:
            with open(asked, "w", encoding="utf-8") as f:
                f.write(cameras)
        else:
            log("the new addresses could not be asked: going on with the cameras of before")
    names = lambda k: [setup.plain(x, ()) for x in e[k].split(",") if x.strip()] if e.get(k) else None
    if wrong := setup.choose(e["HOUSE"], names("VEHICLES"), names("FACES")):
        log("there is no camera", ", ".join(wrong), "- the names are printed above on the first start, and in", e["HOUSE"] + "/house.json")


def main():
    import companion
    companion.main(os.environ, log)  # first: also while a setting below is still missing
    e = settings(os.environ)
    for k in ("MQTT_HOST", "REOLINK_USER", "REOLINK_PASSWORD"):
        if not e.get(k):
            raise SystemExit(f"{k} is missing")
    e.setdefault("BIG", "/dev/shm/cctv-big")
    for p in (e["DATA"] + "/snaps", e["DATA"] + "/pictures/faces", e["BIG"]):
        os.makedirs(p, exist_ok=True)
    first_time(e)
    subprocess.run([sys.executable, f"{HERE}/house.py"], env=e, check=True)
    if os.path.exists("/proc/cpuinfo") and "avx2" not in open("/proc/cpuinfo").read():
        log("this processor has no AVX2: without an NPU or a graphics chip one picture takes seconds, and the cameras' own detection stays in charge. Is this a virtual machine? Then set its processor type to 'host'")
    stop, running = threading.Event(), {}

    def keep(name, env):
        wait, simpler = 1, ["AVX2", "SSE41"]
        while not stop.is_set():
            t = time.monotonic()
            running[name] = p = subprocess.Popen([sys.executable, f"{HERE}/{name}.py"], env=env, cwd=HERE)
            code = p.wait()
            if stop.is_set():
                return
            wait = 1 if time.monotonic() - t > 60 else min(60, wait * 2)
            log(name, "ended with", code, "- again in", wait, "s")
            if code == -signal.SIGILL and simpler:  # some virtual machines name instructions that they do not have
                env = {**env, "ONEDNN_MAX_CPU_ISA": simpler.pop(0)}
                log("the processor refused an instruction: from now on only", env["ONEDNN_MAX_CPU_ISA"])
            stop.wait(wait)

    def end(*_):
        stop.set()
        for p in list(running.values()):
            p.terminate()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, end)
    threads = [threading.Thread(target=keep, args=x) for x in programs(e).items()]
    for t in threads:
        t.start()
    for t in threads:
        while t.is_alive():
            t.join(1)


if __name__ == "__main__":
    main()
