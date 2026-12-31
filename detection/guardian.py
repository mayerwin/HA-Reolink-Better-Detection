"""Keeps the cameras' OWN "siren when I see a person" quiet while our trigger decides, and gives it back when anything is wrong.

Each camera can sound its siren by itself, without Home Assistant. That stays switched on exactly as before (arming and disarming do not change); this program only
blanks hours in the siren's weekly schedule, on a camera for which Home Assistant says "our trigger is in charge". It gives the schedule back at once when Home
Assistant says so, after LOST_S without a word from Home Assistant or without a sign of life of the trigger, and when it is stopped.
Optional second net, for when the whole server dies: a small program of yours on another machine asks GET :8977/quiet every WATCH_EVERY seconds, and when no answer
comes it switches on the sirens of the cameras in the last one. Its visits are only watched: when two in a row are missing (WATCH_S), Home Assistant sends a message, and the sirens
stay on our trigger (a dead routine is no reason to go back to Reolink). Third net, should both die: only the current hour is blank, from minute RENEW also the next (10 to 70 minutes).
The recorder's buzzer (same schedule, per channel) is blanked without an end: it is no safety net, and its web service is fragile.

The same with the cameras' own phone notifications, if somebody wants only ours: switch.cctv_trigger_reolink_messages, on until it is switched off. The hours of the
schedule are blanked for people, and for vehicles on the cameras where we report vehicles; animals and other movement stay. The on/off switch of the notifications
is not touched. People have schedules of their own here, so the original is kept in DATA/push.json until every hour is given back.

Reads MQTT_* and REOLINK_* from the environment; never prints them. SIRENS=0: leave the sirens and the buzzer alone. Commands: only the V20 ones that Home Assistant's own library uses."""
import contextlib, json, os, re, signal, ssl, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import house

CAMS, NVR, CHANNEL = house.HOSTS, house.RECORDER, house.of("recorder_channel")
BASE, LOST_S, RENEW, ON = "cctv-trigger", 25, 50, "1" * 168
WATCH_EVERY, WATCH_S, PORT = 300, 660, 8977
SIRENS, KEEP = os.environ.get("SIRENS", "1") != "0", os.path.join(os.environ.get("DATA", "/data"), "push.json")
BOTH = f"{BASE}/reolink-messages"  # "ON" = Reolink notifies too, "OFF" = only we do. The broker keeps the last choice; none = ON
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


def places(cam):
    """Who may send a notification for this camera: itself (or the recorder it hangs on), and the recorder that also has it."""
    out = [(CAMS[cam], house.CHANNEL[cam], False)]
    if NVR and CAMS[cam] != NVR and CHANNEL.get(cam) is not None:
        out.append((NVR, CHANNEL[cam], True))
    return out


class Push:
    """The hours in which the cameras notify by themselves. kept: {"address channel": {"own": {kind: table}, "blank": the hours that we may have emptied}}."""
    def __init__(self, path=KEEP):
        self.path, self.lock, self.recorder, self.silent = path, threading.Lock(), threading.Lock(), {}
        try:
            with open(path, encoding="utf-8") as f:
                self.kept = json.load(f)
        except (OSError, ValueError):
            self.kept = {}

    def keep(self, key, value):
        """On the disk before the camera is changed: without it an hour would stay empty for good."""
        with self.lock:
            if self.kept.get(key) == value:
                return
            kept = {k: v for k, v in {**self.kept, key: value}.items() if v}
            with open(self.path + ".new", "w", encoding="utf-8") as f:
                json.dump(kept, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(self.path + ".new", self.path)
            self.kept = kept

    def set(self, cam, muted):
        for ip, channel, recorder in places(cam):
            key = f"{ip} {channel}"
            before = self.kept.get(key)
            if not before and (not muted or time.monotonic() < self.silent.get(key, -1e9)):
                continue
            with self.recorder if ip == NVR else contextlib.nullcontext(), Reolink(ip) as r:  # the recorder's web service is fragile: one at a time
                get = lambda: r.call("GetPushV20", {"channel": channel})["Push"]
                now = get()
                if recorder and not before and not now.get("enable"):
                    self.silent[key] = time.monotonic() + 86400  # it does not notify: ask again tomorrow
                    continue
                table = now["schedule"]["table"]
                kinds = [k for k in ("AI_PEOPLE", *(("AI_VEHICLE",) if cam in house.having("vehicles") else ())) if len(table.get(k) or "") == 168]
                kinds += [k for k in (before or {}).get("own", {}) if k not in kinds and k in table]
                gone = (before or {}).get("blank", ON)  # "0" = an hour that we may have emptied
                # as the owner wants it: what the camera says now (it may have been changed in the app), and in the hours that we emptied what was there before
                own = {k: "".join(o if b == "0" and n == "0" else n for n, o, b in zip(table[k], (before or {"own": {}})["own"].get(k, table[k]), gone)) for k in kinds}
                hours = ON
                if muted:
                    clock = r.call("GetTime", {})["Time"]
                    hours = blank(clock["hour"], clock["min"])
                want = {k: "".join("0" if h == "0" else o for o, h in zip(own[k], hours)) for k in kinds}
                if any(table[k] != want[k] for k in kinds):
                    self.keep(key, {"own": own, "blank": "".join(min(a, b) for a, b in zip(gone, hours))})
                    r.call("SetPushV20", {"Push": {"schedule": {"channel": channel, "table": want}}})
                    new = get()["schedule"]["table"]
                    if any(new[k] != want[k] for k in kinds):
                        raise RuntimeError("notification schedule not taken over")
                self.keep(key, {"own": own, "blank": hours} if muted else None)

    def lines(self):
        """For the watcher: what to give back if this program vanishes."""
        return "".join(f"push {k} {v['own'].get('AI_PEOPLE', '-')} {v['own'].get('AI_VEHICLE', '-')}\n" for k, v in sorted(self.kept.items()))


class Guardian:
    def __init__(self):
        import paho.mqtt.client as mqtt
        self.told, self.told_at, self.alive_at, self.stop = set(), -1e9, {}, threading.Event()
        self.kick, self.watched_at, self.round_at, self.doubt = threading.Event(), None, time.monotonic(), False
        self.siren = {c: None for c in CAMS}   # (muted, slot) in force; None = unknown
        self.buzz, self.buzz_retry, self.failed, self.said = {c: None for c in CAMS}, 0.0, {}, None
        self.push, self.only_ours, self.pushed, self.push_failed, self.push_again = Push(), False, {c: None for c in CAMS}, set(), {}
        self.called = None
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{BASE}-guardian")
        self.c.will_set(f"{BASE}/guardian/status", "offline", 1, True)
        self.c.on_connect, self.c.on_message = self.connected, self.message
        house.broker(self.c, 15)
        self.c.loop_start()
        threading.Thread(target=self.serve, daemon=True).start()

    def connected(self, c, u, flags, code, props):
        log("MQTT:", code)
        if not code.is_failure:
            c.publish("homeassistant/switch/cctv_trigger/reolink_messages/config", json.dumps({
                "name": "Reolink notifies too", "unique_id": "cctv_trigger_reolink_messages", "default_entity_id": "switch.cctv_trigger_reolink_messages", "icon": "mdi:message-badge",
                "command_topic": f"{BOTH}/set", "retain": True, "state_topic": BOTH, "entity_category": "config", "json_attributes_topic": f"{BASE}/guardian/state",
                "availability_topic": f"{BASE}/guardian/status", "availability_template": "{{ 'offline' if value == 'offline' else 'online' }}",
                "device": {"identifiers": ["cctv_trigger"], "name": "CCTV trigger", "manufacturer": "HA-Reolink-Better-Detection"}}), 1, True)
            c.publish(BOTH, "OFF" if self.only_ours else "ON", 1, True)
            c.subscribe([(f"{BASE}/ha/in-charge", 1), (f"{BASE}/+/watching", 0), (f"{BOTH}/set", 1)])
            self.said = self.called = None
            self.call_out()

    def message(self, c, u, m):
        try:
            if m.topic.endswith("/watching"):
                if m.payload == b"ON":
                    self.alive_at[m.topic.split("/")[1]] = time.monotonic()
                return
            if m.topic == f"{BOTH}/set":
                if m.payload in (b"ON", b"OFF"):
                    self.only_ours = m.payload == b"OFF"
                    c.publish(BOTH, m.payload, 1, True)
                    self.call_out()
                    self.kick.set()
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

    def call_out(self):
        """online = its loss matters: it keeps something of the cameras quiet, or would. idle = nothing to do"""
        s = "online" if SIRENS or self.only_ours else "idle"
        if s != self.called:
            self.c.publish(f"{BASE}/guardian/status", s, 1, True)
            self.called = s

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
        return {"push_quiet": self.push_quiet(), "push_failed": sorted(self.push_failed), "only_ours": self.only_ours, "watcher_visit_s": age(self.watched_at), "ha_word_s": age(self.told_at), "round_s": age(self.round_at), "in_charge": sorted(self.told),
                "quiet": sorted(c for c, v in self.siren.items() if v and v[0]), "failed": sorted(self.failed)}

    def serve(self):
        g = self

        class H(BaseHTTPRequestHandler):
            timeout = 5

            def do_GET(self):
                cams = g.visited(self.client_address[0]) if self.path == "/quiet" else None
                out = json.dumps(g.state()) + "\n" if self.path == "/state" and self.client_address[0] == "127.0.0.1" else None if cams is None else "ok " + " ".join(cams) + "\n" + g.push.lines()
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

    def push_quiet(self):
        return sorted(c for c, v in self.pushed.items() if v and v[0])

    def one_push(self, cam):
        """The camera's own notifications. With the switch on and nothing to give back, no camera is ever asked."""
        for _ in range(2):
            muted = self.only_ours and self.wanted(cam)
            key = (muted, self.slot() if muted else 0)
            if self.pushed[cam] == key or time.monotonic() < self.push_again.get(cam, -1e9) and muted:
                return
            try:
                self.push.set(cam, muted)
                if (self.pushed[cam] or (False,))[0] != muted:
                    log(cam, "own notifications", "quiet: ours come" if muted else "come again")
                self.pushed[cam] = key
                self.push_failed.discard(cam)
            except Exception as x:
                self.pushed[cam], self.push_again[cam] = None, time.monotonic() + 60  # making quiet can wait, giving back can not
                if cam not in self.push_failed:
                    log(cam, "FAILED to set the notification schedule, trying again:", type(x).__name__, re.sub("token=[^& ]*", "", str(x))[:100])
                self.push_failed.add(cam)
                return

    def round(self, cam):
        if SIRENS:
            self.one(cam)
        self.one_push(cam)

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
                    self.doubt, self.siren, self.pushed = False, {c: None for c in CAMS}, {c: None for c in CAMS}  # look at every camera again
                list(pool.map(self.round, CAMS))
                self.tell()
                if SIRENS and time.monotonic() > self.buzz_retry:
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
            log("stopping: giving back what was quiet")
            for _ in range(4):
                list(pool.map(self.round, CAMS))
                if all((self.siren[c] == (False, 0) or not SIRENS) and self.pushed[c] == (False, 0) for c in CAMS):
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
        s = json.dumps({"quiet": sorted(c for c, v in self.siren.items() if v and v[0]), "failed": sorted(self.failed), "watcher": "never seen" if self.watched_at is None else "ok" if self.watched() else "lost",
                        "push_quiet": self.push_quiet(), "push_failed": sorted(self.push_failed)})
        if s != self.said and self.c.is_connected():
            self.c.publish(f"{BASE}/guardian/state", s, 1, True)
            self.said = s


if __name__ == "__main__":
    g = Guardian()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *a: (g.stop.set(), g.kick.set()))
    g.run()
