"""Keeps the cameras' OWN "siren when I see a person" quiet while our trigger decides, and gives it back when anything is wrong.

Each camera can sound its siren by itself, without Home Assistant. That stays switched on exactly as before (arming and disarming do not change); this program only
blanks hours in the siren's weekly schedule, on a camera for which Home Assistant says "our trigger is in charge". It gives the schedule back at once when Home
Assistant says so, after LOST_S without a word from Home Assistant or without a sign of life of the trigger, and when it is stopped.
Optional second net, for when the whole server dies: a small program of yours on another machine asks GET :8977/quiet every WATCH_EVERY seconds, and when no answer
comes it switches on the sirens of the cameras in the last one. Its visits are only watched: when two in a row are missing (WATCH_S), Home Assistant sends a message, and the sirens
stay on our trigger (a dead routine is no reason to go back to Reolink). Third net, should both die: only the current hour is blank, from minute RENEW also the next (10 to 70 minutes).
The recorder's buzzer (same schedule, per channel) is blanked without an end: it is no safety net, and its web service is fragile.

Reads MQTT_* and REOLINK_* from the environment; never prints them. Commands: only the V20 ones that Home Assistant's own library uses."""
import json, os, re, signal, ssl, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import house

CAMS, NVR, CHANNEL = house.HOSTS, house.RECORDER, house.of("recorder_channel")
BASE, LOST_S, RENEW, ON = "cctv-trigger", 25, 50, "1" * 168
WATCH_EVERY, WATCH_S, PORT = 300, 660, 8977
_ctx = ssl._create_unverified_context()  # self-signed certificates


def log(*a):
    print(time.strftime("%F %T"), *a, flush=True)


class Reolink:
    """One short session: login, commands, logout."""
    def __init__(self, ip):
        self.ip, self.tok = ip, None

    def call(self, cmd, param):
        url = f"https://{self.ip}/api.cgi?cmd={cmd}" + (f"&token={self.tok}" if self.tok else "")
        req = urllib.request.Request(url, json.dumps([{"cmd": cmd, "action": 0, "param": param}]).encode(), {"Content-Type": "application/json"})
        r = json.loads(urllib.request.urlopen(req, context=_ctx, timeout=8).read())[0]
        if r.get("code") != 0:
            raise RuntimeError(f"{cmd}: {(r.get('error') or {}).get('detail')}")
        return r.get("value") or {}

    def __enter__(self):
        self.tok = self.call("Login", {"User": {"Version": "0", "userName": os.environ["REOLINK_USER"], "password": os.environ["REOLINK_PASSWORD"]}})["Token"]["name"]
        return self

    def __exit__(self, *a):
        try:
            self.call("Logout", {})
        except Exception:
            pass


def blank(hour, minute):
    """The whole week on, except this hour and, from minute RENEW, the next; on every day (so it does not matter which day the table starts with)."""
    day = "".join("0" if h in (hour, (hour + (minute >= RENEW - 2)) % 24) else "1" for h in range(24))  # - 2: the camera's clock may be a little behind
    return day * 7


def siren(cam, muted):
    """Set the camera's people schedule, read it back. Returns the table that is in force. The on/off switch is never sent."""
    with Reolink(CAMS[cam]) as r:
        clock = r.call("GetTime", {})["Time"]  # the camera's own clock decides
        want = blank(clock["hour"], clock["min"]) if muted else ON
        now = r.call("GetAudioAlarmV20", {"channel": house.CHANNEL[cam]})["Audio"]
        if now["schedule"]["table"]["AI_PEOPLE"] != want:
            r.call("SetAudioAlarmV20", {"Audio": {"schedule": {"channel": house.CHANNEL[cam], "table": {"AI_PEOPLE": want}}}})
            new = r.call("GetAudioAlarmV20", {"channel": house.CHANNEL[cam]})["Audio"]
            if new["schedule"]["table"]["AI_PEOPLE"] != want:
                raise RuntimeError("schedule not taken over")
        return want


def buzzer(cam, muted):
    want = "0" * 168 if muted else ON
    with Reolink(NVR) as r:
        for step in ("look", "check"):
            if r.call("GetBuzzerAlarmV20", {"channel": CHANNEL[cam]})["Buzzer"]["schedule"]["table"]["AI_PEOPLE"] == want:
                return
            if step == "check":
                raise RuntimeError("buzzer schedule not taken over")
            time.sleep(0.3)
            r.call("SetBuzzerAlarmV20", {"Buzzer": {"schedule": {"channel": CHANNEL[cam], "table": {"AI_PEOPLE": want}}}})
            time.sleep(0.3)


class Guardian:
    def __init__(self):
        import paho.mqtt.client as mqtt
        self.told, self.told_at, self.alive_at, self.stop = set(), -1e9, {}, threading.Event()
        self.kick, self.watched_at, self.round_at, self.doubt = threading.Event(), None, time.monotonic(), False
        self.siren = {c: None for c in CAMS}   # (muted, slot) in force; None = unknown
        self.buzz, self.buzz_retry, self.failed, self.said = {c: None for c in CAMS}, 0.0, {}, None
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{BASE}-guardian")
        self.c.will_set(f"{BASE}/guardian/status", "offline", 1, True)
        self.c.on_connect, self.c.on_message = self.connected, self.message
        house.broker(self.c, 15)
        self.c.loop_start()
        threading.Thread(target=self.serve, daemon=True).start()

    def connected(self, c, u, flags, code, props):
        log("MQTT:", code)
        if not code.is_failure:
            c.subscribe([(f"{BASE}/ha/in-charge", 1), (f"{BASE}/+/watching", 0)])
            c.publish(f"{BASE}/guardian/status", "online", 1, True)
            self.said = None

    def message(self, c, u, m):
        try:
            if m.topic.endswith("/watching"):
                if m.payload == b"ON":
                    self.alive_at[m.topic.split("/")[1]] = time.monotonic()
                return
            if m.retain:
                return  # an old word is no sign of life
            told = {x for x in json.loads(m.payload)["cameras"] if x in CAMS}
            self.told_at = time.monotonic()
            if told != self.told:
                self.told = told
                self.kick.set()
        except Exception as x:
            log("message ignored:", type(x).__name__)

    def visited(self, ip):
        """The second machine asks: which cameras do I give back should you vanish?  All of them, always: one may go quiet right after this visit, and giving
        back a siren that is on changes nothing.  None = no answer: not the watcher, or this program hangs"""
        if ip != os.environ.get("WATCHER_IP", house.WATCHER) or time.monotonic() - self.round_at > 60:
            return None
        now = time.monotonic()
        self.doubt = self.doubt or (self.watched_at is not None and now - self.watched_at > WATCH_EVERY + 15)  # late: it may have acted meanwhile
        self.watched_at = now
        return sorted(CAMS.values())

    def state(self):
        """To look at it, only on this machine: curl http://127.0.0.1:8977/state"""
        age = lambda t: None if t is None or t < 0 else round(time.monotonic() - t)
        return {"watcher_visit_s": age(self.watched_at), "ha_word_s": age(self.told_at), "round_s": age(self.round_at), "in_charge": sorted(self.told),
                "quiet": sorted(c for c, v in self.siren.items() if v and v[0]), "failed": sorted(self.failed)}

    def serve(self):
        g = self

        class H(BaseHTTPRequestHandler):
            timeout = 5

            def do_GET(self):
                cams = g.visited(self.client_address[0]) if self.path == "/quiet" else None
                out = json.dumps(g.state()) + "\n" if self.path == "/state" and self.client_address[0] == "127.0.0.1" else None if cams is None else "ok " + " ".join(cams) + "\n"
                self.send_response(404 if out is None else 200)
                self.end_headers()
                self.wfile.write((out or "").encode())

            def log_message(self, *a):
                pass
        ThreadingHTTPServer(("", PORT), H).serve_forever()

    def watched(self):
        return self.watched_at is not None and time.monotonic() - self.watched_at < WATCH_S

    def wanted(self, cam):
        now = time.monotonic()
        return cam in self.told and now - self.told_at < LOST_S and now - self.alive_at.get(cam, -1e9) < LOST_S

    @staticmethod
    def slot():
        """Changes once an hour, at minute RENEW: then the blank hours move on."""
        return int((time.time() - RENEW * 60) // 3600)

    def one(self, cam):
        for _ in range(2):  # the wish may change while we write
            muted = self.wanted(cam)
            key = (muted, self.slot() if muted else 0)
            if self.siren[cam] == key:
                return
            try:
                siren(cam, muted)
                if self.siren[cam] is None or self.siren[cam][0] != muted:
                    log(cam, "own siren", "waits: our trigger decides" if muted else "reacts by itself again")
                self.siren[cam] = key
                self.failed.pop(cam, None)
            except Exception as x:
                self.siren[cam] = None
                if cam not in self.failed:
                    log(cam, "FAILED to set the siren schedule, trying again:", type(x).__name__, re.sub("token=[^& ]*", "", str(x))[:100])
                self.failed[cam] = "quiet" if muted else "armed"
                return

    def run(self):
        with ThreadPoolExecutor(len(CAMS)) as pool:
            while not self.stop.is_set():
                self.round_at = time.monotonic()
                if self.doubt:
                    self.doubt, self.siren = False, {c: None for c in CAMS}  # look at every camera again
                list(pool.map(self.one, CAMS))
                self.tell()
                if time.monotonic() > self.buzz_retry:
                    for cam in CHANNEL:
                        m = self.wanted(cam)
                        if self.buzz[cam] != m:
                            try:
                                buzzer(cam, m)
                                self.buzz[cam] = m
                            except Exception as x:
                                self.buzz_retry = time.monotonic() + 120
                                log("recorder buzzer: not set, again in 2 minutes:", type(x).__name__, re.sub("token=[^& ]*", "", str(x))[:100])
                                break
                self.kick.wait(3)
                self.kick.clear()
            self.told = set()
            log("stopping: giving the sirens back")
            for _ in range(4):
                list(pool.map(self.one, CAMS))
                if all(self.siren[c] == (False, 0) for c in CAMS):
                    break
            for cam in CAMS:
                try:
                    if self.buzz[cam]:
                        buzzer(cam, False)
                except Exception:
                    break
        self.tell()
        self.c.publish(f"{BASE}/guardian/status", "offline", 1, True).wait_for_publish(3)

    def tell(self):
        s = json.dumps({"quiet": sorted(c for c, v in self.siren.items() if v and v[0]), "failed": sorted(self.failed), "watcher": "never seen" if self.watched_at is None else "ok" if self.watched() else "lost"})
        if s != self.said and self.c.is_connected():
            self.c.publish(f"{BASE}/guardian/state", s, 1, True)
            self.said = s


if __name__ == "__main__":
    g = Guardian()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *a: (g.stop.set(), g.kick.set()))
    g.run()
