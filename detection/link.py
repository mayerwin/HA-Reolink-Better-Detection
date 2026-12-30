"""Sensors in Home Assistant over MQTT:
  binary_sensor.cctv_trigger_<camera>_person, ..._vehicle   ON with every firing second; Home Assistant switches OFF after OFF_S without one
  binary_sensor.cctv_trigger_<camera>_watching                       sign of life every BEAT_S, only while pictures of this camera are really being judged
  switch.cctv_trigger_<camera>_4k   (cameras with faces) read the 4K stream all the time. The broker keeps the last choice; none = off
"watching" is what the failsafe trusts (failsafe.py of the integration, guardian.py). It stops when no picture was judged for STALE_S, when judging one raised an
error, when the detector fails its test picture (trigger.py), or when this program, the network or the broker is gone (it then runs out in Home Assistant after
EXPIRE_S). So a dead trigger can never look like a quiet night. Off without MQTT_HOST (tests, replays). Publishing only queues: it never delays the detection."""
import json, os, threading, time
import house

BASE, OFF_S, BEAT_S, STALE_S, EXPIRE_S, ERROR_S, QUIET_S = "cctv-trigger", 10, 3, 8, 10, 30, 30
BIG_CAMS = house.having("faces")


class Link:
    def __init__(self, cams, vehicle_cams, log):
        self.seen_at, self.bad_until, self.said, self.c, self.log = {}, {}, {}, None, log
        self.fired_at, self.lock = {}, threading.Lock()
        self.big, self.on_big = {c: False for c in BIG_CAMS}, None
        self.pic_at = {}  # camera -> when its last picture arrived, judged or not
        self.cams = list(cams)
        self.kinds = [(c, "person") for c in cams] + [(c, "vehicle") for c in vehicle_cams]
        if not os.environ.get("MQTT_HOST"):
            return
        import paho.mqtt.client as mqtt
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=BASE)
        self.c.will_set(f"{BASE}/status", "offline", 1, True)
        self.c.on_connect = self.connected
        self.c.on_message = self.message
        self.c.on_disconnect = lambda c, u, f, code, p: log("Home Assistant link lost:", code)
        house.broker(self.c, 15)
        self.c.loop_start()
        threading.Thread(target=self.beat, daemon=True).start()

    def connected(self, c, u, flags, code, props):
        self.log("Home Assistant link:", code)
        if code.is_failure:
            return
        for cam, kind in self.kinds + [(x, "watching") for x in self.cams]:
            c.publish(f"homeassistant/binary_sensor/cctv_trigger/{cam}_{kind}/config", json.dumps({
                "name": f"{cam.capitalize()} {kind}", "unique_id": f"cctv_trigger_{cam}_{kind}", "default_entity_id": f"binary_sensor.cctv_trigger_{cam}_{kind}",
                "state_topic": f"{BASE}/{cam}/{kind}", "icon": {"person": "mdi:walk", "vehicle": "mdi:car", "watching": "mdi:heart-pulse"}[kind],
                **({"expire_after": EXPIRE_S, "entity_category": "diagnostic"} if kind == "watching" else {"off_delay": OFF_S}),
                "availability_topic": f"{BASE}/status",
                "device": {"identifiers": ["cctv_trigger"], "name": "CCTV trigger", "manufacturer": "HA-Reolink-Better-Detection"}}), 1, True)
        for cam in BIG_CAMS:
            c.publish(f"homeassistant/switch/cctv_trigger/{cam}_4k/config", json.dumps({
                "name": f"{cam.capitalize()} 4K all the time", "unique_id": f"cctv_trigger_{cam}_4k", "default_entity_id": f"switch.cctv_trigger_{cam}_4k", "icon": "mdi:video-4k-box",
                "command_topic": f"{BASE}/{cam}/4k/set", "retain": True, "state_topic": f"{BASE}/{cam}/4k", "availability_topic": f"{BASE}/status", "entity_category": "config",
                "device": {"identifiers": ["cctv_trigger"], "name": "CCTV trigger", "manufacturer": "HA-Reolink-Better-Detection"}}), 1, True)
            c.publish(f"{BASE}/{cam}/4k", "ON" if self.big[cam] else "OFF", 1, True)
        if BIG_CAMS:  # an empty list is an error for paho, and ends the connection
            c.subscribe([(f"{BASE}/{cam}/4k/set", 1) for cam in BIG_CAMS])
        c.publish(f"{BASE}/house", json.dumps(house.public()), 1, True)  # the panel shows these cameras
        c.publish(f"{BASE}/status", "online", 1, True)
        for cam, kind in self.kinds:  # not "unknown" until the first sighting: automations wait for off -> on
            c.publish(f"{BASE}/{cam}/{kind}", "OFF", 0)
        self.said.clear()

    def message(self, c, u, m):
        try:
            cam, on = m.topic.split("/")[1], m.payload == b"ON"
            if cam in self.big and on != self.big[cam]:
                self.big[cam] = on
                if self.on_big:
                    self.on_big(cam, on)
            c.publish(f"{BASE}/{cam}/4k", "ON" if on else "OFF", 1, True)
        except Exception as x:
            self.log("switch not understood:", type(x).__name__, str(x)[:80])

    def start_big(self, f):
        self.on_big = f
        for cam, on in self.big.items():
            if on:
                f(cam, True)

    def looked(self, cam):
        self.seen_at[cam] = time.monotonic()

    def error(self, cam):
        """Judging a picture of this camera failed: say so at once and for ERROR_S, somebody may be standing there."""
        self.bad_until[cam] = time.monotonic() + ERROR_S
        self.say(cam)

    def watching(self, cam):
        now = time.monotonic()
        return now - self.seen_at.get(cam, -1e9) < STALE_S and now > self.bad_until.get(cam, -1e9)

    def fire(self, cam, kind):
        if self.c and self.c.is_connected():  # never queue for later: an old sighting must not arrive as a new one
            with self.lock:
                self.fired_at[cam, kind] = time.monotonic()
                self.c.publish(f"{BASE}/{cam}/{kind}", "ON", 0)

    def quiet(self):
        """Home Assistant forgets these sensors when it restarts or reloads MQTT ("unknown" until the next sighting, and automations wait for off -> on), so what
        is quiet is said again every QUIET_S. The lock keeps an OFF from overtaking an ON."""
        for cam, kind in self.kinds:
            with self.lock:
                if time.monotonic() - self.fired_at.get((cam, kind), -1e9) > OFF_S + 2:
                    self.c.publish(f"{BASE}/{cam}/{kind}", "OFF", 0)

    def event(self, rec):
        """A new visit: the phone message starts from this, pictures.py makes the picture."""
        if self.c and self.c.is_connected():
            self.c.publish(f"{BASE}/event", json.dumps(rec), 0)

    def box(self, cam, kind, b):
        if self.c and self.c.is_connected():
            self.c.publish(f"{BASE}/{cam}/box", json.dumps({"kind": kind, "box": [round(v, 4) for v in b]}), 0)

    def soon(self, cam):
        """A vehicle seems to start moving, usually 5 to 25 s before it counts as driving. For whoever wants to get ready for it."""
        if self.c and self.c.is_connected():
            self.c.publish(f"{BASE}/{cam}/soon", "1", 0)

    def say(self, cam):
        ok = self.watching(cam)
        if self.c and self.c.is_connected() and (ok or self.said.get(cam) is not False):
            self.c.publish(f"{BASE}/{cam}/watching", "ON" if ok else "OFF", 0)
            self.said[cam] = ok

    def beat(self):
        said = 0
        while True:
            for cam in self.cams:
                self.say(cam)
            if self.c.is_connected():  # how many cameras send pictures: tells restarting cameras from a broken detection
                self.c.publish(f"{BASE}/cameras", sum(time.monotonic() - t < 6 for t in list(self.pic_at.values())), 0)
                if time.monotonic() - said >= QUIET_S:
                    said = time.monotonic()
                    self.quiet()
            time.sleep(BEAT_S)
