"""One message on the phone per visit, that gets better by itself: text at once, then the picture (about 0.1 s later), then the name if the face is known.
It makes a sound once: Android and iOS replace a message with the same tag, "alert_once" keeps the later steps silent. A message that was swiped away never comes
back: the app reports the swipe, and no further step is sent. A tap opens the visit in the panel, which removes the message.
Every visit is a group of its own: Android opens the newest message by itself, with its picture large, but not when it lies in a group with others (from the sixth
waiting visit on Android groups them all the same). iPhones stack by the group, and never open a message by themselves: one group for all there.
The phone gets the picture from Home Assistant with its own login: it is never public and never at Google or Apple."""
from __future__ import annotations

import asyncio
import json
import logging
import time

from homeassistant.components import mqtt
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util, slugify

_LOGGER = logging.getLogger(__name__)
BASE = "cctv-trigger"
OLD_S, PICTURE_S, NAME_S = 60, 5, 75
NOBODY = ("", "unknown", "no face seen", "unavailable")


class Messages:
    def __init__(self, hass: HomeAssistant, opts: dict, wanted):
        self.hass, self.opts, self.wanted, self.offs, self.gone = hass, opts, wanted, [], []
        self.pictures: dict[str, float] = {}

    async def start(self):
        self.offs.append(await mqtt.async_subscribe(self.hass, f"{BASE}/event", self.event, 0))
        for e in ("mobile_app_notification_cleared", "mobile_app_notification_action", "cctv_message_tapped"):
            self.offs.append(self.hass.bus.async_listen(e, self.closed))

    @callback
    def stop(self):
        for f in self.offs:
            f()

    @callback
    def closed(self, event):
        tag = str(event.data.get("tag") or "")
        if not tag.startswith("cctv-") or tag in self.gone:
            return
        self.gone = [*self.gone, tag][-40:]
        # after a tap: remove the message on every phone. After a swipe: also remove a step that was already on its way
        self.hass.async_create_task(self.send(None, "clear_notification", {"tag": tag, "ttl": 0, "priority": "high"}))

    @property
    def quiet(self):
        q = self.opts.get("quiet")
        return bool(q) and (s := self.hass.states.get(q["entity"])) is not None and s.state in q["states"]

    def apple(self, service):
        return any(e.data.get("manufacturer") == "Apple" and service == f"notify.mobile_app_{slugify(e.data.get('device_name', ''))}" for e in self.hass.config_entries.async_entries("mobile_app"))

    async def send(self, title, message, data):
        async def one(service):
            own = {**data, "group": "cctv"} if "group" in data and self.apple(service) else data
            try:
                await self.hass.services.async_call(*service.split(".", 1), {**({"title": title} if title else {}), "message": message, "data": own}, blocking=True)
            except Exception as x:  # noqa: BLE001  one phone less must not stop the others
                _LOGGER.warning("message not sent with %s: %s", service, type(x).__name__)
        await asyncio.gather(*map(one, self.opts["phones"]))

    @callback
    def event(self, m):
        try:
            e = json.loads(m.payload)
            fresh = time.time() - e["t"] < OLD_S and {"id", "cam", "kind", "boxes"} <= set(e)
        except (ValueError, KeyError, TypeError):
            return
        if fresh and (e.get("test") or self.wanted() and not self.quiet and e["kind"] in self.opts.get("kinds", ("person", "vehicle"))):
            self.hass.async_create_background_task(self.visit(e), f"{BASE} message")

    async def until(self, entity, true, seconds):
        """Wait until true(state of the entity) holds. Returns that state, or None."""
        ok, got = asyncio.Event(), []

        @callback
        def look(_=None):
            if (s := self.hass.states.get(entity)) and true(s):
                got.append(s)
                ok.set()
        off = async_track_state_change_event(self.hass, entity, look)
        try:
            look()
            await asyncio.wait_for(ok.wait(), max(0.1, seconds))
            return got[0]
        except TimeoutError:
            return None
        finally:
            off()

    async def visit(self, e):
        cam, tag, n, person = e["cam"], f"cctv-{e['id']}", len(e["boxes"]), e["kind"] == "person"
        what = ("Person" if n <= 1 else f"{n} people") if person else ("Vehicle" if n <= 1 else f"{n} vehicles")
        title = lambda w: " · ".join(filter(None, ("TEST" if e.get("test") else "", w, cam.capitalize())))
        text = dt_util.as_local(dt_util.utc_from_timestamp(e["t"])).strftime("%H:%M:%S")
        look = {"tag": tag, "group": tag, "channel": "Cameras", "importance": "high", "priority": "high", "ttl": 0, "alert_once": True, "color": "#FFB300" if person else "#40A9FF",
                "notification_icon": "mdi:walk" if person else "mdi:car", "when": int(e["t"]), "clickAction": f"/camera-detection/message/{tag}", "url": f"/camera-detection/message/{tag}",
                "sticky": "true", "timeout": 86400, "confirmation": True}
        done = lambda: tag in self.gone or self.quiet and not e.get("test")
        await self.send(title(what), text, look)
        when = lambda s: (t := dt_util.parse_datetime(s.state)) is not None and t.timestamp() >= e["t"]
        if not await self.until(f"image.cctv_{cam}_visit", when, PICTURE_S) or done():
            return
        look["image"] = f"/api/image_proxy/image.cctv_{cam}_visit?v={e['id']}"
        await self.send(title(what), text, look)
        shown, i = None, 0
        while person and not e.get("test") and (left := NAME_S - (time.time() - e["t"])) > 0 and i < 8:  # every new name of this visit
            s = await self.until(f"sensor.cctv_{cam}_who", lambda s: s.attributes.get("id") == e["id"] and s.state not in (*NOBODY, shown), left)
            if not s or done():
                return
            shown, i = s.state, i + 1
            await self.send(title(shown), text, {**look, "image": f"{look['image']}-name{i}"})
