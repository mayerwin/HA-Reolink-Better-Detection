"""Camera detection: the sidebar panel of the detection.

  Live     what the detector sees now, with its boxes, and how it has been doing for 24 h
  Visits   people and vehicles of the last days, how fast the phone had the message
  a visit  full screen: its picture, then the recording, or live. The recording comes straight from the recorder (NVR), nothing is stored here
  Faces    review, people, filtered out, settings: what frigate-better-face-recognition was. Kept in store.py; known faces go to the detection by themselves
  Settings the painted areas (areas.py): used by our detection and written to the Reolink camera; and who decides, 4K, arming

Everything passes through MQTT, which both sides already use: no port, no login, nothing to open on the other machine. Admins only.
Pictures of the cameras are made only while somebody looks.
Added in Settings > Devices & services, or with `cctv_detection:` in the YAML configuration (options.py), which then wins over the settings page.
failsafe.py: who decides on each camera, and the messages when ours fails. messages.py: the phone messages for visits."""
from __future__ import annotations

import asyncio
import base64
from collections import defaultdict
from contextlib import aclosing
from datetime import datetime, timedelta
import json
import logging
import os
import re
import struct
import time
import uuid

from aiohttp import web

from homeassistant.components import frontend, mqtt, panel_custom
from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady, Unauthorized
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .areas import Areas
from .failsafe import Failsafe
from .messages import Messages
from .options import SCHEMA
from .store import Store

_LOGGER = logging.getLogger(__name__)
DOMAIN, BASE = "cctv_detection", "cctv-trigger"
LIVE_OPTIONS = ("phones", "group", "kinds", "quiet")  # a change of these needs no new start
CONFIG_SCHEMA = SCHEMA
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]
HERE = os.path.dirname(os.path.abspath(__file__))
KEEP_RECEIPTS = 300
FRESH = 5  # s: the recorder writes in blocks and has nearly everything older than this. Asked for a moment that is still to come, it sends other footage
LONGEST = 180  # s of one clip
ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = re.compile(r"^[^\W_][\w '.-]{0,29}$")


class Box:
    """The faces (store.py, always in the executor), the receipts of the phone, and what the detection has to know of both."""

    def __init__(self, hass: HomeAssistant):
        self.hass, self.store = hass, Store(hass.config.path("cctv_faces"), f"{hass.config.media_dirs.get('local', hass.config.path('media'))}/cctv_faces")
        self.receipts: dict[str, dict] = {}
        self.house: dict = {"cameras": []}  # which cameras there are, from the detection (trigger/house.py); the last answer is kept for a start without it
        self.last = 0.0
        self.on_house = lambda: None

    def do(self, f, *a):
        return self.hass.async_add_executor_job(f, *a)

    def load(self):
        self.store.open()
        self.receipts = json.loads(self.store.meta("receipts") or "{}")
        self.house = json.loads(self.store.meta("house") or '{"cameras": []}')
        self.last = float(self.store.meta("last") or 0)

    async def gallery(self):
        """The known faces, kept by the broker: the detection gets them at once and at every start."""
        names, emb, junk = await self.do(self.store.gallery)
        s = await self.do(self.store.settings)
        if names:
            b64 = lambda x: base64.b64encode(x).decode()
            await mqtt.async_publish(self.hass, f"{BASE}/gallery", json.dumps({"names": names, "emb": b64(emb), "junk": b64(junk), "same": s["match"], "junk_at": s["junk"]}), 1, True)

    async def add(self, d):
        """A face the detection saw."""
        if not ID.match(d["id"]):
            return
        get = lambda k: base64.b64decode(d[k]) if d.get(k) else None
        new = await self.do(self.store.add, d, get("emb"), get("jpg"), get("scene"))
        self.last = max(self.last, d["t"])
        await self.do(self.store.meta, "last", str(self.last))
        if new and (await self.do(self.store.settings))["auto_name"]:
            await self.gallery()


class Link:
    """Questions to the detection and its live pictures, over MQTT."""

    def __init__(self, hass, box, areas):
        self.hass, self.box, self.areas = hass, box, areas
        self.told = asyncio.Condition()  # the detection said which area it uses
        self.open: dict[str, asyncio.Future] = {}
        self.live: dict[str, tuple] = {}  # camera -> (number, head, jpeg, when)
        self.asked: dict[str, float] = {}
        self.news = defaultdict(asyncio.Condition)
        self.offs = []

    @property
    def cams(self):
        return [c["name"] for c in self.box.house["cameras"]]

    async def start(self):
        async def face(m):
            try:
                await self.box.add(json.loads(m.payload))
            except Exception as x:  # noqa: BLE001
                _LOGGER.warning("face not taken: %s", type(x).__name__)

        async def live(m):
            cam, p = m.topic.split("/")[1], m.payload
            if cam in self.cams:
                n = struct.unpack(">I", p[:4])[0]
                self.live[cam] = (self.live.get(cam, (0,))[0] + 1, p[4:4 + n].decode(), p[4 + n:], time.monotonic())
                async with self.news[cam]:
                    self.news[cam].notify_all()

        async def painted(m):
            cam = m.topic.split("/")[1]
            if re.fullmatch("[a-z]+", cam):  # may come before the list of the cameras
                d = json.loads(m.payload)
                async with self.told:
                    self.areas.used[cam] = {k: d[k] for k in ("cols", "rows", "grid")}
                    self.told.notify_all()

        async def house(m):
            d = json.loads(m.payload)
            if d["cameras"] and d != self.box.house:
                self.box.house = d
                await self.box.do(self.box.store.meta, "house", json.dumps(d))
                self.box.on_house()

        @callback
        def answer(m):
            f = self.open.pop(m.topic.rsplit("/", 1)[1], None)
            if f and not f.done():
                f.set_result(m.payload)

        async def listen(topic, f, qos, **kw):
            self.offs.append(await mqtt.async_subscribe(self.hass, f"{BASE}/{topic}", f, qos, **kw))
        await listen("house", house, 1)
        await listen("face", face, 1)
        await listen("+/area/in-use", painted, 1)
        for cam in self.areas.kept:
            await self.paint(cam)
        await listen("+/live", live, 0, encoding=None)
        await listen("answer/+", answer, 0, encoding=None)

    async def ask(self, what, wait=10, **kw):
        i = uuid.uuid4().hex
        self.open[i] = f = self.hass.loop.create_future()
        try:
            await mqtt.async_publish(self.hass, f"{BASE}/ask", json.dumps({"id": i, "what": what, **kw}), 0, False)
            return await asyncio.wait_for(f, wait)
        finally:
            self.open.pop(i, None)

    async def paint(self, cam):
        """Kept by the broker: the detection gets it at once, or as soon as it is back."""
        await mqtt.async_publish(self.hass, f"{BASE}/{cam}/area", json.dumps(self.areas.now(cam)), 1, True)

    async def painted(self, cam, grid, wait=6):
        """Does the detection use this area now?"""
        async with self.told:
            try:
                await asyncio.wait_for(self.told.wait_for(lambda: self.areas.used[cam]["grid"] == grid), wait)
            except TimeoutError:
                return False
        return True

    async def camera(self, cam, area, write):
        """The area in the Reolink camera itself (pictures.py has the login): None = the same, else what is wrong."""
        try:
            r = json.loads(await self.ask("camera-area", 40, cam=cam, area=area, write=write))
        except TimeoutError:
            return "The detection does not answer."
        if r.get("error"):
            return "The camera does not answer."
        return "The camera holds another area." if r["differs"] else None

    async def picture(self, cam, after, fps):
        """The next picture after number `after`. Asking keeps the camera's pictures coming for a few seconds."""
        now = time.monotonic()
        if now - self.asked.get(cam, 0) > 3:
            self.asked[cam] = now
            await mqtt.async_publish(self.hass, f"{BASE}/view", json.dumps({"cams": [cam], "s": 8, "fps": fps}), 0, False)
        async with self.news[cam]:
            await asyncio.wait_for(self.news[cam].wait_for(lambda: cam in self.live and self.live[cam][0] != after and self.live[cam][3] > now - 2), 6)
        return self.live[cam][:3]


class _View(HomeAssistantView):
    requires_auth = True

    def admin(self, request):
        if not request["hass_user"].is_admin:
            raise Unauthorized
        return self.anyone(request)

    def anyone(self, request):
        """What the page behind a phone message needs (/camera-visit): for everybody with an account, like Home Assistant's own camera and recording pages."""
        if DOMAIN not in request.app["hass"].data:
            raise web.HTTPServiceUnavailable
        return request.app["hass"].data[DOMAIN]


class Live(_View):
    url, name = "/api/cctv_detection/live/{cam}", "api:cctv_detection:live"

    async def get(self, request, cam):
        link = self.anyone(request)["link"]
        if cam not in link.cams:
            return web.Response(status=404)
        try:
            n, head, jpg = await link.picture(cam, int(request.query.get("after", 0)), min(5.0, float(request.query.get("fps", 5))))
        except (TimeoutError, ValueError):
            return web.Response(status=503)
        return web.Response(body=jpg, content_type="image/jpeg", headers={"X-Number": str(n), "X-Look": head, "Cache-Control": "no-store"})


class House(_View):
    """The cameras of this house, for the panel."""
    url, name = "/api/cctv_detection/house", "api:cctv_detection:house"

    async def get(self, request):
        d = self.anyone(request)
        o = d["opts"]
        return self.json({**d["box"].house, "entities": d["entities"](), "phones": o.get("phones") or [], "group": bool(o.get("group")), "yaml": [k for k in ("phones", "group") if k in d["entry"].data]})


class Told(_View):
    """The phone messages. POST tapped: somebody opened one (their own account may not send events to Home Assistant). POST settings {"phones"} or {"group"}: the panel."""
    url, name = "/api/cctv_detection/messages/{what:tapped|settings}", "api:cctv_detection:messages"

    async def post(self, request, what):
        d, hass = self.anyone(request), request.app["hass"]
        try:
            b = await request.json()
            if what == "tapped":
                tag, phone = str(b["tag"]), str(b.get("phone") or "")
                if not re.fullmatch(r"cctv-[A-Za-z0-9_-]{1,64}", tag) or not re.fullmatch(r"[a-z0-9_.]{0,100}", phone):
                    raise ValueError
                hass.bus.async_fire("cctv_message_tapped", {"tag": tag, **({"phone": phone} if phone else {})}, context=self.context(request))
                return self.json({"ok": 1})
            self.admin(request)
            entry, new = d["entry"], {}
            if "phones" in b:
                new["phones"] = sorted(set(b["phones"]))
                known = {*(f"notify.{n}" for n in hass.services.async_services_for_domain("notify") if n.startswith("mobile_app_")), *(d["opts"].get("phones") or [])}
                if not known.issuperset(new["phones"]):
                    raise ValueError
            if "group" in b:
                new["group"] = b["group"] is True
        except (KeyError, ValueError, TypeError):
            return self.json({"error": "not understood"}, status_code=400)
        if fixed := [k for k in new if k in entry.data]:
            return self.json({"error": f"{fixed[0]} is set in the YAML configuration"}, status_code=409)
        hass.config_entries.async_update_entry(entry, options={**entry.options, **new})
        if new.get("phones") == []:  # nobody gets ours any more: Reolink's own must not stay off (guardian.py)
            await mqtt.async_publish(hass, f"{BASE}/reolink-messages/set", "ON", 1, True)
        return self.json({"ok": 1})


class Ask(_View):
    url, name = "/api/cctv_detection/ask/{what}", "api:cctv_detection:ask"

    async def get(self, request, what):
        d = self.anyone(request)
        if what not in ("visits", "day", "picture"):
            return web.Response(status=404)
        kw = {"visit": request.query.get("visit", "")} if what == "picture" else {}
        try:
            r = await d["link"].ask(what, **kw)
        except TimeoutError:
            return self.json({"error": "no answer"}, status_code=503)
        if what == "picture" and r[:2] == b"\xff\xd8":
            return web.Response(body=r, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
        r = json.loads(r)
        if isinstance(r, dict) and r.get("error"):
            return self.json(r, status_code=404)
        if what == "visits":
            told = d["box"].receipts
            if d["opts"].get("phones") or any(x.get("phone") for x in told.values()):  # without any phone there is nothing to say about it
                for e in r:
                    e["phone"] = told.get(e["id"])
        return self.json(r)


class Faces(_View):
    url, name = "/api/cctv_detection/faces", "api:cctv_detection:faces"

    async def get(self, request):
        """?view=review|groups|people|person|filtered. Always with the numbers for the tabs, the known names and the settings."""
        box, view = self.admin(request)["box"], request.query.get("view", "review")
        st = box.store

        def work():
            cards, out = st.review()
            people = st.people()
            slim = lambda r: {k: r.get(k) for k in ("id", "visit", "cam", "t", "q", "det", "who", "like", "why", "scene", "box")}
            r = {"counts": {"review": len(cards), "people": len(people), "filtered": len(out) + (junk := len(st.junk()))}, "names": [p["name"] for p in people], "settings": st.settings(), "faces": sum(map(len, cards))}
            if view == "review":
                r["cards"] = [[slim(f) for f in c] for c in cards]
            elif view == "groups":
                r["groups"] = [{**g, "faces": [{**slim(f), "near": f["near"]} for f in g["faces"]]} for g in st.groups()]
            elif view == "people":
                r["people"] = people
            elif view == "person":
                r["items"] = [slim(f) for f in st.person(request.query.get("name", ""))]
            elif view == "filtered":
                r["items"] = [slim(f) for f in sorted(out + st.junk(), key=lambda f: -(f["t"] or 0))] if junk or out else []
            return r
        return self.json(await box.do(work))

    async def post(self, request):
        """{"do": "name", "ids": [...], "name": ...} | junk | back | delete | {"do": "set", "key", "value"} | {"do": "rename", "from", "to"}"""
        box, d = self.admin(request)["box"], await request.json()
        do, ids = d.get("do"), [i for i in d.get("ids", []) if isinstance(i, str) and ID.match(i)]
        name = " ".join(str(d.get("name") or d.get("to") or "").split())
        bad = self.json({"error": "That name cannot be used."}, status_code=400)
        try:
            if do == "set":
                await box.do(box.store.set, d["key"], d["value"])
                n = 1
            elif do == "rename":
                if not NAME.match(name):
                    return bad
                n = await box.do(box.store.rename, str(d["from"]), name)
            elif do in ("name", "junk", "back", "delete"):
                if do == "name" and not NAME.match(name):
                    return bad
                n = await box.do(box.store.change, ids, do, name)
            else:
                raise ValueError
        except (KeyError, ValueError, TypeError):
            return self.json({"error": "not understood"}, status_code=400)
        await box.gallery()
        return self.json({"ok": n})


class Add(_View):
    """Pictures added to a person by hand: the detection finds the face in it."""
    url, name = "/api/cctv_detection/add", "api:cctv_detection:add"

    async def post(self, request):
        d, name = self.admin(request), " ".join(request.query.get("name", "").split())
        jpg = await request.read()
        if not NAME.match(name) or not jpg or len(jpg) > 4_000_000:
            return self.json({"error": "That name or picture cannot be used."}, status_code=400)
        try:
            r = json.loads(await d["link"].ask("embed", 30, jpg=base64.b64encode(jpg).decode()))
        except TimeoutError:
            return self.json({"error": "The detection does not answer."}, status_code=503)
        if r.get("error"):
            return self.json({"error": "No face found in this picture." if r["error"] == "no face" else "This picture cannot be read."}, status_code=422)
        i = f"own-{uuid.uuid4().hex[:16]}"
        await d["box"].do(d["box"].store.add, {"id": i, "t": time.time(), "q": r["q"], "det": r["det"]}, base64.b64decode(r["emb"]), base64.b64decode(r["jpg"]), None, name)
        await d["box"].gallery()
        return self.json({"ok": 1, "q": r["q"]})


class Face(_View):
    url, name = "/api/cctv_detection/{what:face|scene}/{i}", "api:cctv_detection:face"

    async def get(self, request, what, i):
        box = self.admin(request)["box"]
        b = await box.do(box.store.picture if what == "face" else box.store.scene, i) if ID.match(i) else None
        if not b:
            return web.Response(status=404)
        return web.Response(body=b, content_type="image/webp" if b[:4] == b"RIFF" else "image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


class Clip(_View):
    """A piece of the recorder's 24/7 recording as mp4, passed on while it arrives (first picture after about 0.4 s). Uses the connection of Home Assistant's Reolink
    integration and the same call as its media browser. The same start always gives the same pieces, one per key picture, so a clip can grow while the visit goes on."""
    url, name = "/api/cctv_detection/clip/{cam}", "api:cctv_detection:clip"

    async def get(self, request, cam):
        link = self.anyone(request)["link"]
        hass, q = request.app["hass"], request.query
        try:
            start, end = int(float(q["from"])), int(float(q["to"]))
        except (KeyError, ValueError):
            return web.Response(status=400)
        if cam not in link.cams or q.get("stream", "sub") not in ("sub", "main"):
            return web.Response(status=404)
        end = min(end, start + LONGEST, int(time.time() - FRESH))
        if end - start < 2:
            return web.Response(status=204)  # too fresh, ask again in a second
        api = next((h for e in hass.config_entries.async_loaded_entries("reolink") if (h := e.runtime_data.host.api).is_nvr), None)
        ch = next((c for c in api.channels if re.sub("[^a-z]", "", api.camera_name(c).lower()) == cam), None) if api else None
        if ch is None:
            return web.Response(status=503)
        out = None
        try:
            async with aclosing(api.baichuan.stream_mp4(ch, datetime.fromtimestamp(start), datetime.fromtimestamp(end), q.get("stream", "sub"), get_ffmpeg_manager(hass).binary)) as parts:
                async with asyncio.timeout(60) as limit:
                    limit.reschedule(hass.loop.time() + 12)  # for the first picture
                    async for part in parts:
                        if out is None:
                            limit.reschedule(hass.loop.time() + 60)
                            out = web.StreamResponse(headers={"Content-Type": "video/mp4", "Cache-Control": "no-store", "X-To": str(end)})
                            await out.prepare(request)
                        await out.write(part)
        except (ConnectionError, asyncio.CancelledError):
            raise  # the page was closed or wants something else
        except Exception as x:  # noqa: BLE001  the recorder ends some clips with an error after the last picture
            _LOGGER.debug("clip of %s: %s", cam, type(x).__name__)
        if out is None:
            return web.Response(status=204 if time.time() - end < 15 else 503)
        await out.write_eof()
        return out


class Painted(_View):
    """One camera's painted area. GET: the one in use, its history, who was seen (what=seen), whether the camera holds the same (what=camera). POST {"grid"}: use it."""
    url, name = "/api/cctv_detection/area/{cam}", "api:cctv_detection:area"
    busy = asyncio.Lock()

    async def get(self, request, cam):
        d = self.admin(request)
        link, areas, what = d["link"], d["areas"], request.query.get("what", "")
        if cam not in link.cams:
            return web.Response(status=404)
        if cam not in areas.used:
            return web.Response(status=503)
        if what == "seen":
            try:
                return self.json(json.loads(await link.ask("seen", 15, cam=cam)))
            except TimeoutError:
                return web.Response(status=503)
        if what == "camera":
            return self.json({"wrong": await link.camera(cam, areas.used[cam], False)})
        return self.json({**areas.used[cam], "versions": areas.kept.get(cam, {}).get("versions", [])[::-1]})

    async def post(self, request, cam):
        d = self.admin(request)
        link, areas = d["link"], d["areas"]
        if cam not in link.cams:
            return web.Response(status=404)
        try:
            grid = (await request.json())["grid"]
        except (ValueError, KeyError, TypeError):
            grid = None
        if why := areas.bad(cam, grid):
            return self.json({"error": why}, status_code=400)
        async with self.busy:
            await d["box"].do(areas.add, cam, grid, request["hass_user"].name)
            await link.paint(cam)
            ours = await link.painted(cam, grid)
            wrong = await link.camera(cam, areas.now(cam), True)
        _LOGGER.info("painted area of %s changed: detection %s, camera %s", cam, "ok" if ours else "not confirmed", wrong or "ok")
        return self.json({"ours": ours, "wrong": wrong, "versions": areas.kept[cam]["versions"][::-1]})


class Panel(HomeAssistantView):
    """The page itself (no data in it). The address carries the file's date: Home Assistant's service worker keeps a copy per address and would
    show the old page once on every device. Changed without a restart: that once still happens.
    No .js in the address: some proxies keep those for hours, whatever we say."""
    url, name, requires_auth = "/cctv_detection/panel", "cctv_detection:panel", False

    async def get(self, request):
        return web.FileResponse(f"{HERE}/static/panel.js", headers={"Cache-Control": "no-cache", "Content-Type": "text/javascript"})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    for v in (House, Told, Live, Ask, Faces, Add, Face, Clip, Painted, Panel):
        hass.http.register_view(v())
    if DOMAIN in config:
        hass.async_create_task(hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_IMPORT}, data=config[DOMAIN] or {}))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady("MQTT is not available")
    opts = {**entry.options, **entry.data}
    box = Box(hass)
    await hass.async_add_executor_job(box.load)
    areas = Areas(hass.config.path("cctv_areas"))
    await hass.async_add_executor_job(areas.load)
    link = Link(hass, box, areas)
    page = int((await hass.async_add_executor_job(os.stat, f"{HERE}/static/panel.js")).st_mtime)
    safe = Failsafe(hass, opts) if opts.get("failsafe", True) else None

    def entities():
        """What the panel shows and switches; it leaves out what this house does not have."""
        own = safe.entity_ids() if safe and not safe.shadow else {}
        return {**own, **{k: opts[k] for k in ("wanted", "in_charge", "mode", "mode_disarmed", "disarm", "at_once", "messages", "live") if opts.get(k)}}

    hass.data[DOMAIN] = {"box": box, "link": link, "areas": areas, "failsafe": safe, "entities": entities, "opts": opts, "entry": entry}
    await panel_custom.async_register_panel(
        hass, frontend_url_path="camera-detection", webcomponent_name="cctv-detection-panel", module_url=f"/cctv_detection/panel?v={page}",
        sidebar_title="Camera detection", sidebar_icon="mdi:cctv", require_admin=True, embed_iframe=False)
    await panel_custom.async_register_panel(  # one visit, for everybody who gets the messages; not in the sidebar
        hass, frontend_url_path="camera-visit", webcomponent_name="cctv-detection-panel", module_url=f"/cctv_detection/panel?v={page}", require_admin=False, embed_iframe=False)

    @callback
    def cameras():
        if safe:
            safe.set_cameras(link.cams)

    box.on_house = cameras
    if safe:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        cameras()  # the ones of the last time; the detection says it again
        await safe.start()
    messages = Messages(hass, opts, lambda: safe is None or safe.wanted)
    await messages.start()
    entry.async_on_unload(messages.stop)

    @callback
    def visit(m):
        """Remember when Home Assistant heard of a visit, to see how long the phone took."""
        try:
            e = json.loads(m.payload)
            box.receipts[e["id"]] = {"seen": e["t"], "heard": round(time.time(), 2)}
            for k in list(box.receipts)[:-KEEP_RECEIPTS]:
                del box.receipts[k]
        except (ValueError, KeyError):
            pass

    async def receipt(event):
        """The phone confirms every step of a message (text, picture, name) with the message's tag. Counted on the phone that is first."""
        tag = str(event.data.get("tag", ""))
        r = box.receipts.get(tag[5:]) if tag.startswith("cctv-") else None
        if r is not None and r.setdefault("by", event.data.get("phone")) == event.data.get("phone"):
            r.setdefault("phone", []).append(round(time.time(), 2))
            if len(r["phone"]) <= 3:
                await box.do(box.store.meta, "receipts", json.dumps(box.receipts))

    async def begin(_=None):
        while not mqtt.is_connected(hass):  # the broker may start after Home Assistant
            await asyncio.sleep(1)
        await link.start()
        link.offs.append(await mqtt.async_subscribe(hass, f"{BASE}/event", visit, 0))
        await box.gallery()
        try:
            await link.ask("faces", after=box.last)  # seen while Home Assistant was away
        except TimeoutError:
            pass

    async def tidy(_):
        await box.do(box.store.tidy)

    entry.async_on_unload(async_track_time_interval(hass, tidy, timedelta(hours=6)))
    entry.async_on_unload(hass.bus.async_listen("mobile_app_notification_received", receipt))
    entry.async_on_unload(entry.add_update_listener(changed))
    if hass.state is CoreState.running:
        entry.async_create_background_task(hass, begin(), f"{DOMAIN} start")
    else:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, begin)
    return True


async def changed(hass: HomeAssistant, entry: ConfigEntry):
    d, new, rest = hass.data.get(DOMAIN), {**entry.options, **entry.data}, lambda o: {k: v for k, v in o.items() if k not in LIVE_OPTIONS}
    if d and rest(d["opts"]) == rest(new):
        d["opts"].clear()
        d["opts"].update(new)  # the same dictionary that messages.py and failsafe.py read
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    d = hass.data[DOMAIN]
    if d["failsafe"] and not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    for off in d["link"].offs:
        off()
    if d["failsafe"]:
        d["failsafe"].stop()
    frontend.async_remove_panel(hass, "camera-detection")
    frontend.async_remove_panel(hass, "camera-visit")
    await d["box"].do(d["box"].store.close)
    del hass.data[DOMAIN]
    return True
