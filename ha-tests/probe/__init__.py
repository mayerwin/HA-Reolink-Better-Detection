"""The test house: broker, simulated detection and cameras, a script of failures (STORY), and a record of everything that comes out. Then it stops Home Assistant."""
import asyncio, json, os, time

from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_STARTED, EVENT_STATE_CHANGED
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from . import stories
from .broker import Broker

BASE, CAMS = "cctv-trigger", ["driveway", "porch", "garden", "terrace", "backyard", "workshop", "alley"]


class House:
    def __init__(self, hass):
        self.hass, self.b, self.out, self.t0 = hass, Broker(), [], None
        self.cams = os.environ.get("CAMS", ",".join(CAMS)).split(",")
        self.alive, self.online, self.bad = set(), False, []
        self.sent = []  # (service, data, message) of every phone message

    def now(self):
        return round(time.time() - self.t0, 1) if self.t0 else -1

    def rec(self, what, value):
        if self.t0:
            self.out.append([self.now(), what, value])

    def pub(self, topic, payload, retain=False):
        self.b.publish(f"{BASE}/{topic}", payload if isinstance(payload, str) else json.dumps(payload), retain)

    def check(self, name, ok, more=""):
        print("ok  " if ok else "FAIL", name, "" if ok else more, flush=True)
        ok or self.bad.append(name)

    async def up(self, *cams):
        """The detection starts, or these cameras are watched again."""
        if not self.online:
            self.online = True
            self.pub("status", "online", True)
        self.alive |= set(cams or self.cams)

    def down(self, *cams, say=False):
        self.alive -= set(cams)
        for c in cams if say else ():
            self.pub(f"{c}/watching", "OFF")

    def die(self):
        self.online, self.alive = False, set()
        self.pub("status", "offline", True)

    async def beat(self):
        while True:
            if self.online:
                for c in self.cams:
                    if c in self.alive:
                        self.pub(f"{c}/watching", "ON")
                self.pub("cameras", str(len(self.alive)))
            await asyncio.sleep(3)

    def reolink(self, cam, on):
        self.hass.states.async_set(f"binary_sensor.{cam}_person", "on" if on else "off")

    async def do(self, service, **data):
        await self.hass.services.async_call(*service.split(".", 1), data, blocking=True)

    async def at(self, t):
        await asyncio.sleep(max(0, self.t0 + t - time.time()))

    def state(self, e):
        s = self.hass.states.get(e)
        return s and s.state


async def async_setup(hass, config):
    h = House(hass)
    await h.b.start()
    h.pub("house", {"cameras": [{"name": c, "wide": c in ("driveway", "porch"), "small": [896, 512], "vehicles": c == "driveway", "faces": c in ("driveway", "porch")} for c in h.cams]}, True)
    for c in h.cams:
        h.reolink(c, False)
        for k, icon in (("person", 10), ("vehicle", 10), ("watching", None)):  # what trigger/link.py announces
            h.b.publish(f"homeassistant/binary_sensor/cctv_trigger/{c}_{k}/config", json.dumps({"name": f"{c} {k}", "unique_id": f"cctv_trigger_{c}_{k}", "default_entity_id": f"binary_sensor.cctv_trigger_{c}_{k}",
                "state_topic": f"{BASE}/{c}/{k}", **({"off_delay": icon} if icon else {"expire_after": 10}), "availability_topic": f"{BASE}/status"}), True)
        h.b.publish(f"homeassistant/image/cctv_trigger/{c}_visit/config", json.dumps({"name": f"{c} visit", "unique_id": f"cctv_trigger_{c}_visit", "default_entity_id": f"image.cctv_{c}_visit",
            "image_topic": f"{BASE}/{c}/visit", "content_type": "image/jpeg"}), True)
        h.b.publish(f"homeassistant/sensor/cctv_trigger/{c}_who/config", json.dumps({"name": f"{c} who", "unique_id": f"cctv_trigger_{c}_who", "default_entity_id": f"sensor.cctv_{c}_who", "state_topic": f"{BASE}/{c}/who",
            "value_template": "{{ value_json.who }}", "json_attributes_topic": f"{BASE}/{c}/who"}), True)
    # somebody gave the entities other names: that must not matter
    names = {"cctv_detection_in_charge": "sensor.who_decides", **{f"cctv_detection_{c}_in_charge": f"binary_sensor.{c}_ours" for c in CAMS}, **{f"cctv_detection_{c}_person": f"binary_sensor.somebody_{c}" for c in CAMS}}
    watch = set(names.values())

    @callback
    def changed(e):
        i, old, new = e.data["entity_id"], e.data["old_state"], e.data["new_state"]
        if i in watch and new and (not old or (old.state, old.attributes.get("source")) != (new.state, new.attributes.get("source"))):
            if not (new.state in ("off", "unknown", "unavailable") and (not old or old.state in ("off", "unknown", "unavailable")) and (not old or old.attributes.get("source") == new.attributes.get("source"))):
                h.rec(i, [new.state, new.attributes.get("source")])
        if i.startswith("persistent_notification"):
            h.rec("state", i)

    @callback
    def called(e):
        d = e.data
        if d["domain"] == "notify" or (d["domain"], d["service"]) == ("script", "tell_everybody"):
            s = d["service_data"]
            if d["domain"] == "notify" and d["service"].startswith("mobile_app_"):
                h.sent.append((d["service"], s.get("data") or {}, s.get("message")))
            h.rec("message", [s.get("title"), s.get("message"), (s.get("data") or {}).get("tag"), (s.get("data") or {}).get("image")])
        if (d["domain"], d["service"]) == ("logbook", "log"):
            h.rec("logbook", d["service_data"]["message"])
    word = [None]

    def heard(topic, payload):
        if topic == f"{BASE}/ha/in-charge":
            w = sorted(json.loads(payload)["cameras"])
            h.last_word = time.time()
            if w != word[0]:
                word[0] = w
                h.rec("word", w)
    h.b.heard.append(heard)
    hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
    hass.bus.async_listen(EVENT_CALL_SERVICE, called)
    hass.bus.async_listen("logbook_entry", lambda e: h.rec("logbook", e.data["message"]))
    from homeassistant.components import persistent_notification as pn
    from homeassistant.helpers.dispatcher import async_dispatcher_connect
    async_dispatcher_connect(hass, pn.SIGNAL_PERSISTENT_NOTIFICATIONS_UPDATED, callback(lambda kind, n: [h.rec("kept message", [str(kind), i, x["message"]]) for i, x in n.items() if i.startswith("cctv_") and str(kind) != "current"]))

    async def phone(call):
        pass
    for n in ("mobile_app_phone_c", "mobile_app_a", "mobile_app_b"):
        hass.services.async_register("notify", n, phone)

    async def run(_):
        try:
            hass.async_create_background_task(h.beat(), "beat")
            from homeassistant.components import mqtt
            while not mqtt.is_connected(hass):
                await asyncio.sleep(1)
            await asyncio.sleep(8)
            reg = er.async_get(hass)
            for u, e in names.items():
                d, dom = ("sensor", "sensor") if e.startswith("sensor") else ("binary_sensor", "binary_sensor")
                if (now := reg.async_get_entity_id(d, "cctv_detection", u)) and now != e and os.environ.get("RENAME", "1") == "1":
                    reg.async_update_entity(now, new_entity_id=e)
            await asyncio.sleep(1)
            h.t0 = time.time()
            await getattr(stories, os.environ["STORY"])(h)
        except Exception as x:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            h.bad.append(repr(x))
        with open(f"/out/{os.environ['STORY']}.json", "w") as f:
            json.dump(h.out, f, indent=0)
        print("STORY DONE" if not h.bad else f"STORY FAILED {h.bad}", flush=True)
        await asyncio.sleep(1)
        os._exit(bool(h.bad))
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, run)
    return True
