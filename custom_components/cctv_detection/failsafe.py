"""Who decides on each camera: our detection, or the camera's own (Reolink) when ours is not alive. For any number of cameras.

  watching    the detection sends a sign of life every 3 s for every camera whose pictures it really judges (trigger/link.py); it runs out after EXPIRE_S
  in charge   wanted, and watching for START_S without a break. Goes off STOP_S after the last sign of life ran out: about 26 s after the last judged picture
  person      what an alarm listens to. Ours while in charge AND watching this second, else the camera's own sensor. So the alarm changes over at once, STOP_S only
              delays the message and the sirens

After a Home Assistant start the camera's own detection decides until ours was alive for START_S.
guardian.py (optional, on the detection's side) keeps the cameras' own sirens quiet while ours decides. It has to hear the word below every WORD_S: if Home Assistant
dies, the sirens are back within about 30 s.

Messages: a failure stays in Home Assistant and on the phone until somebody dismisses it, also over restarts of Home Assistant. What is over within seconds, or most
cameras restarting together, is only a line in the logbook. With "shadow" nothing is sent at all: the entities can be compared with an older setup."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
import json
import logging
import math
import re

from homeassistant.components import mqtt, persistent_notification as pn
from homeassistant.components.logbook import async_log_entry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, STATE_ON
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
DOMAIN, BASE = "cctv_detection", "cctv-trigger"
START_S, STOP_S, EXPIRE_S, PERSON_S, WORD_S = 60, 8, 10, 10, 10
TOGETHER_S, SOON_S, RESTART_S, AFTER_START_S = 3, 10, 150, 240
CONFIRM_S, CONFIRM_TRIES = 60, 30
FAILED, RESTORED, GUARDIAN = "cctv_trigger_failed", "cctv_trigger_restored", "cctv_guardian_problem"


class Camera:
    def __init__(self, name):
        self.name, self.watching, self.seen, self.charge = name, False, False, False
        self.fallback: str | None = None
        self.timers: dict[str, Callable] = {}

    def stop(self, what):
        if f := self.timers.pop(what, None):
            f()


class Failsafe:
    def __init__(self, hass: HomeAssistant, opts: dict):
        self.hass, self.opts, self.cams = hass, opts, {}
        self.shadow = bool(opts.get("shadow"))
        self.wanted_id: str | None = opts.get("wanted")  # an entity of the house, or our own switch (switch.py sets own_wanted)
        self.own_wanted = True
        self.online, self.pictures = False, -1
        self.guardian: dict = {}  # {"status", "state"}
        self.kept = {"open": [], "reported": [], "guardian": False}
        self.store = Store(hass, 1, f"{DOMAIN}.failsafe")
        self.listeners: list[Callable] = []
        self.new_cameras: list[Callable] = []
        self.offs: list[Callable] = []
        self.lost_since = None  # a decision about a loss is being made: further cameras within TOGETHER_S join it
        self.guard_timers: dict[str, Callable] = {}
        self.unfollow: Callable | None = None
        self.changed_ = asyncio.Event()

    # ------------------------------------------------------------------ state
    @property
    def wanted(self):
        return self.hass.states.is_state(self.wanted_id, STATE_ON) if self.wanted_id else self.own_wanted

    def ours(self, c: Camera):
        return c.charge and c.watching

    def person(self, c: Camera):
        return c.seen if self.ours(c) else bool(c.fallback) and self.hass.states.is_state(c.fallback, STATE_ON)

    def source(self, c: Camera):
        return "own trigger" if self.ours(c) else "Reolink" if c.fallback else "none"

    @property
    def in_charge(self):
        n, all_ = sum(c.charge for c in self.cams.values()), len(self.cams)
        return "own trigger" if n and n == all_ else f"own trigger on {n} of {all_}" if n else "Reolink"

    def entity_ids(self):
        """For the panel."""
        get = lambda domain, key: er.async_get(self.hass).async_get_entity_id(domain, DOMAIN, f"{DOMAIN}_{key}")
        return {"wanted": self.wanted_id or get("switch", "wanted"), "in_charge": get("sensor", "in_charge")}

    def later(self, seconds, f):
        """Like async_call_later, but f always runs in Home Assistant's own loop: a plain function would run in another thread."""
        return async_call_later(self.hass, seconds, callback(lambda now: f(now)))

    @callback
    def tell(self):
        """Something changed: the entities look again, and so does whoever waits in until()."""
        for f in self.listeners:
            f()
        old, self.changed_ = self.changed_, asyncio.Event()
        old.set()

    async def until(self, true, seconds):
        """Wait until true() holds, at most so long. Returns whether it does."""
        end = self.hass.loop.time() + seconds
        while not true():
            left = end - self.hass.loop.time()
            if left <= 0:
                return False
            try:
                await asyncio.wait_for(self.changed_.wait(), left)
            except TimeoutError:
                pass
        return True

    @callback
    def look(self, c: Camera):
        """Runs the two delays of "in charge" after every change of what it depends on."""
        good = self.wanted and c.watching
        if good:
            c.stop("off")
            if not c.charge and "on" not in c.timers:
                c.timers["on"] = self.later(START_S, lambda _: self.charge(c, True))
        else:
            c.stop("on")
            if c.charge and "off" not in c.timers:
                c.timers["off"] = self.later(STOP_S, lambda _: self.charge(c, False))
        self.tell()

    @callback
    def charge(self, c: Camera, on: bool):
        c.stop("on"), c.stop("off")
        c.charge = on
        self.tell()
        self.word()
        if not on and self.wanted and not self.shadow:
            self.lost()
        if on and self.in_charge == "own trigger" and self.kept["reported"] and not self.shadow:
            self.hass.async_create_task(self.restored())

    @callback
    def word(self, _=None):
        """The word to guardian.py: the cameras our detection is in charge of."""
        if not self.shadow and mqtt.is_connected(self.hass):
            self.hass.async_create_task(mqtt.async_publish(self.hass, f"{BASE}/ha/in-charge", json.dumps({"cameras": [n for n, c in self.cams.items() if c.charge]})))

    # ------------------------------------------------------------------ inputs
    @callback
    def set_cameras(self, names):
        for n in [n for n in self.cams if n not in names]:
            c = self.cams.pop(n)
            for t in list(c.timers):
                c.stop(t)
        new = [n for n in names if n not in self.cams]
        for n in new:
            self.cams[n] = Camera(n)
        self.find_fallbacks()
        for f in self.new_cameras:
            f(new)
        self.tell()

    @callback
    def find_fallbacks(self, _=None):
        """The camera's own person sensor: from the options, else the one of the Reolink integration whose device has the camera's name."""
        ents, devs = er.async_get(self.hass), dr.async_get(self.hass)
        plain = lambda s: re.sub("[^a-z]", "", (s or "").lower())
        found = {}
        for e in ents.entities.values():
            if e.platform == "reolink" and e.domain == "binary_sensor" and e.translation_key == "person" and not e.disabled_by and (d := devs.async_get(e.device_id or "")):
                found.setdefault(plain(d.name_by_user or d.name), e.entity_id)
        for n, c in self.cams.items():
            c.fallback = (self.opts.get("fallback") or {}).get(n) or found.get(n)
        self.follow()

    @callback
    def follow(self):
        if self.unfollow:
            self.unfollow()
        ids = [c.fallback for c in self.cams.values() if c.fallback] + ([self.wanted_id] if self.wanted_id else [])

        @callback
        def change(event):
            for c in self.cams.values():
                self.look(c)
        self.unfollow = async_track_state_change_event(self.hass, ids, change) if ids else None

    @callback
    def set_wanted(self, on: bool):
        self.own_wanted = on
        for c in self.cams.values():
            self.look(c)

    @callback
    def message(self, m):
        what = m.topic.split("/")[1:]
        if what == ["status"]:
            self.online = m.payload == "online"
            for c in self.cams.values() if not self.online else ():
                self.life(c, False)
        elif what == ["cameras"]:
            try:
                self.pictures = int(m.payload)
            except ValueError:
                return
            self.again("pictures", 15, self.no_pictures)
            self.tell()
        elif what[0] == "guardian":
            self.guardian_said(what[1], m.payload)
        elif len(what) == 2 and (c := self.cams.get(what[0])):
            if what[1] == "watching":
                self.life(c, m.payload == "ON" and self.online)
            elif what[1] == "person" and not m.retain:
                c.stop("seen")
                c.seen = m.payload == "ON"
                if c.seen:
                    c.timers["seen"] = self.later(PERSON_S, lambda _: self.gone(c))
                self.tell()

    @callback
    def no_pictures(self, _):
        self.pictures = -1  # nobody counts them any more: the detection itself is gone
        self.tell()

    @callback
    def again(self, name, seconds, f):
        if off := self.guard_timers.pop(name, None):
            off()
        self.guard_timers[name] = self.later(seconds, f)

    @callback
    def life(self, c: Camera, on: bool):
        c.stop("beat")
        if on:
            c.timers["beat"] = self.later(EXPIRE_S, lambda _: self.life(c, False))
        if on != c.watching:
            c.watching = on
            self.look(c)

    @callback
    def gone(self, c: Camera):
        c.timers.pop("seen", None)
        c.seen = False
        self.tell()

    # ------------------------------------------------------------------ start and end
    async def start(self):
        self.kept.update(await self.store.async_load() or {})
        for topic, qos in ((f"{BASE}/status", 1), (f"{BASE}/cameras", 0), (f"{BASE}/+/watching", 0), (f"{BASE}/+/person", 0), (f"{BASE}/guardian/+", 1)):
            self.offs.append(await mqtt.async_subscribe(self.hass, topic, self.message, qos))
        self.offs.append(async_track_time_interval(self.hass, self.word, timedelta(seconds=WORD_S)))
        self.offs.append(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self.registry))
        self.offs.append(async_dispatcher_connect(self.hass, pn.SIGNAL_PERSISTENT_NOTIFICATIONS_UPDATED, self.dismissed))
        if self.shadow:
            return
        if self.hass.state is CoreState.running:
            await self.started()
        else:
            self.offs.append(self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, self.started))

    @callback
    def registry(self, event):
        if event.data["action"] != "update" or {"entity_id", "disabled_by", "device_id"} & set(event.data.get("changes", {})):
            e = er.async_get(self.hass).async_get(event.data["entity_id"])
            if event.data["action"] == "remove" or e and e.platform == "reolink":
                self.find_fallbacks()

    async def started(self, _=None):
        self.find_fallbacks()
        if self.kept["open"]:
            self.show_open()
        self.again("start", AFTER_START_S, self.after_start)

    @callback
    def after_start(self, _):
        if self.cams and self.wanted and self.in_charge != "own trigger":
            self.lost()

    @callback
    def stop(self):
        for f in self.offs + list(self.guard_timers.values()) + ([self.unfollow] if self.unfollow else []):
            f()
        self.offs, self.unfollow = [], None
        self.guard_timers.clear()
        for c in self.cams.values():
            for t in list(c.timers):
                c.stop(t)

    # ------------------------------------------------------------------ messages
    async def save(self):
        await self.store.async_save(self.kept)

    def note(self, text):
        async_log_entry(self.hass, "Camera detection", text, DOMAIN)

    @callback
    def lost(self):
        now = self.hass.loop.time()
        if self.lost_since is not None and now - self.lost_since < TOGETHER_S:
            return
        self.lost_since = now
        self.hass.async_create_background_task(self.decide(), f"{DOMAIN} failure")

    async def decide(self):
        """A failure, or something that passes by itself? The change to the camera's own detection never waits for this."""
        await asyncio.sleep(TOGETHER_S)
        n, names = len(self.cams), [c.name.capitalize() for c in self.cams.values() if not c.charge]
        seeing = self.pictures
        if await self.until(lambda: all(c.watching for c in self.cams.values()), SOON_S):
            if await self.until(lambda: self.in_charge == "own trigger", START_S + 15):
                self.note(f"{', '.join(names)}: no picture for some seconds, the camera's own detection stood in for about a minute")
                return
        elif seeing >= 0 and n > 1:
            # Many cameras without a picture while the detection itself is alive: they are restarting, or the network is. No detection could work then.
            many = n - max(2, math.ceil(n / 2))
            if await self.until(lambda: 0 <= self.pictures <= many or self.pictures < 0, 17) and self.pictures >= 0:
                await self.until(lambda: self.pictures in (-1, n), RESTART_S)
                if self.pictures == n:
                    self.note("several cameras were away together for a short time (restart) and are back")
                    return
        lost = sorted(c.name.capitalize() for c in self.cams.values() if not c.charge)
        if not lost or not self.wanted or lost == self.kept["reported"]:
            return
        on = "all cameras" if len(lost) == n else ", ".join(lost)
        when = dt_util.now().strftime("%d %b %H:%M")
        self.kept["reported"], self.kept["open"] = lost, [f"{when} {on}", *self.kept["open"]][:10]
        await self.save()
        self.show_open()
        await self.phone(FAILED, "Camera detection failed", f"{when}: Reolink's own detection decides again on {on}.", until_received=True)

    def show_open(self):
        pn.async_create(self.hass, f"Our own detection stopped working and Reolink's took over: {'; '.join(self.kept['open'])}", "Camera detection failed", FAILED)

    @callback
    def dismissed(self, kind, notifications):
        if kind == "removed" and FAILED in notifications and self.kept["open"]:
            self.kept["open"] = []
            self.hass.async_create_task(self.save())

    async def restored(self):
        self.kept["reported"] = []
        await self.save()
        text = f"{dt_util.now().strftime('%d %b %H:%M')}: our own detection decides again on {'all ' + str(len(self.cams)) + ' cameras' if len(self.cams) > 1 else 'the camera'}."
        pn.async_create(self.hass, text, "Camera detection works again", RESTORED)
        await self.phone(RESTORED, "Camera detection works again", text)

    @callback
    def guardian_said(self, what, payload):
        """The program that sets the cameras' own sirens and notifications. Once it was there, its loss is reported."""
        old = self.trouble()
        if what == "status":
            self.guardian["status"] = payload
            if payload in ("online", "idle") and self.kept["guardian"] != (payload == "online"):  # idle: it keeps nothing quiet, nobody would miss it
                self.kept["guardian"] = payload == "online"
                self.hass.async_create_task(self.save())
        elif what == "state":
            try:
                self.guardian["state"] = json.loads(payload)
            except ValueError:
                return
        new = self.trouble()
        if new != old:
            if off := self.guard_timers.pop("guardian", None):
                off()
            if new and not self.shadow:
                self.again("guardian", 600 if new == "watcher" else 300, self.guardian_problem)

    def trouble(self):
        s = self.guardian.get("state") or {}
        if self.guardian.get("status") == "offline" and self.kept["guardian"]:
            return "gone"
        if s.get("failed"):
            return "failed"
        return "watcher" if s.get("watcher") in ("lost", "never seen") and self.opts.get("watcher") else None

    @callback
    def guardian_problem(self, _):
        why = self.trouble()
        if not why or not self.wanted:
            return
        text = {"gone": "the program that keeps the cameras' own sirens and notifications quiet is not running, so they come by themselves again",
                "failed": f"could not set the own siren of {', '.join(self.guardian.get('state', {}).get('failed', []))}",
                "watcher": "the second watcher does not come any more. Nothing changes for now, but if the detection's machine dies too, the cameras' own sirens stay quiet for up to 70 minutes"}[why]
        text = f"{dt_util.now().strftime('%d %b %H:%M')}: {text}."
        pn.async_create(self.hass, text, "Camera sirens", GUARDIAN)
        self.hass.async_create_task(self.phone(GUARDIAN, "Camera sirens", text, stay=True))

    async def phone(self, tag, title, text, until_received=False, stay=False):
        """To every phone (or script) in "alert". A failure is sent again every minute until a phone confirms that it has it."""
        data = {"tag": tag}
        if until_received or stay:
            data |= {"channel": "Camera detection failure", "importance": "max", "sticky": "true", "persistent": "true", "priority": "high", "ttl": 86400, "color": "#E53935", "notification_icon": "mdi:cctv-off"}
        if until_received:
            data["confirmation"] = True
        got = asyncio.Event()

        @callback
        def received(event):
            if event.data.get("tag") == tag:
                got.set()
        off = self.hass.bus.async_listen("mobile_app_notification_received", received)
        try:
            for _ in range(CONFIRM_TRIES if until_received else 1):
                for service in self.opts.get("alert") or self.opts.get("phones") or []:
                    try:
                        await self.hass.services.async_call(*service.split(".", 1), {"title": title, "message": text, "data": data}, blocking=True)
                    except Exception as x:  # noqa: BLE001  one phone less must not stop the others
                        _LOGGER.warning("message not sent with %s: %s", service, type(x).__name__)
                if not until_received or not (self.opts.get("alert") or self.opts.get("phones")):
                    return
                try:
                    await asyncio.wait_for(got.wait(), CONFIRM_S)
                    return
                except TimeoutError:
                    pass
        finally:
            off()
