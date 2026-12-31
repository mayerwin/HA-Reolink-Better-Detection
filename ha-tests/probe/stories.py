"""What happens in the test house. h.at(t) waits until second t. The first four run against the old package and the new code, and must come out the same."""
import asyncio, json, time


def end(h):
    """The house as it stands at the end of a story, beside the record of what happened."""


async def one_camera(h):
    """Start, a person, one camera fails and comes back, a short gap, switching to Reolink and back."""
    await h.up()
    await h.at(30); h.reolink("alley", True)  # not ours yet: Reolink decides
    await h.at(34); h.reolink("alley", False)
    await h.at(80); h.reolink("alley", True)  # ours decides now: this must not count
    await h.at(85); h.reolink("alley", False)
    await h.at(90); h.pub("alley/person", "ON")
    await h.at(93); h.pub("alley/person", "ON")
    await h.at(110); h.down("backyard")  # fails
    await h.at(125); h.reolink("backyard", True)  # and somebody comes there: Reolink has to see it
    await h.at(130); h.reolink("backyard", False)
    await h.at(170); h.hass.bus.async_fire("mobile_app_notification_received", {"tag": "cctv_trigger_failed"})
    await h.at(190); await h.up("backyard")
    await h.at(275); h.down("workshop", say=True)  # one bad picture: 5 s
    await h.at(280); await h.up("workshop")
    await h.at(300); h.down("alley", "garden")  # longer than the 8 s, back within 10
    await h.at(323); await h.up("alley", "garden")
    await h.at(410); await h.do("input_boolean.turn_off", entity_id="input_boolean.own_detection_wanted")
    await h.at(412); h.reolink("porch", True)
    await h.at(416); h.reolink("porch", False)
    await h.at(430); await h.do("input_boolean.turn_on", entity_id="input_boolean.own_detection_wanted")
    await h.at(505)


async def all_cameras(h):
    """All cameras restart (no message), then the detection dies for good; the phone confirms only the third message; dismissed in Home Assistant."""
    await h.up()
    await h.at(80); h.down(*h.cams)
    await h.at(150); await h.up()
    await h.at(240); h.die()
    await h.at(242); h.reolink("driveway", True)
    await h.at(247); h.reolink("driveway", False)
    await h.at(400); h.hass.bus.async_fire("mobile_app_notification_received", {"tag": "cctv_trigger_failed"})
    await h.at(480); await h.do("persistent_notification.dismiss", notification_id="cctv_trigger_failed")
    await h.at(500); await h.up()
    await h.at(580)


async def never_came(h):
    """The detection is not there when Home Assistant starts; it comes later."""
    await h.at(290); h.hass.bus.async_fire("mobile_app_notification_received", {"tag": "cctv_trigger_failed"})
    await h.at(330); await h.up()
    await h.at(410)


async def sirens(h):
    """guardian.py: works, cannot reach a camera for a while (too short), then for long; vanishes."""
    h.pub("guardian/status", "online", True)
    h.pub("guardian/state", {"quiet": [], "failed": [], "watcher": "ok"}, True)
    await h.up()
    await h.at(20); h.pub("guardian/state", {"quiet": [], "failed": ["alley"], "watcher": "ok"}, True)
    await h.at(200); h.pub("guardian/state", {"quiet": [], "failed": [], "watcher": "ok"}, True)
    await h.at(210); h.pub("guardian/state", {"quiet": [], "failed": ["alley"], "watcher": "ok"}, True)
    await h.at(530); h.pub("guardian/state", {"quiet": [], "failed": [], "watcher": "ok"}, True)
    await h.at(540); h.pub("guardian/status", "offline", True)
    await h.at(860); h.pub("guardian/status", "online", True)
    await h.at(870)


async def phones(h):
    """New code only: the messages for visits."""
    said = lambda: [x[2] for x in h.out if x[1] == "message"]
    jpg = "\xff\xd8"
    def visit(i, cam="driveway", kind="person", n=1, **kw):
        e = {"id": f"{cam}-{int(time.time())}-{kind}{i}", "cam": cam, "kind": kind, "t": round(time.time(), 2), "score": .9, "boxes": [[.1, .1, .2, .5]] * n, "sent": time.time(), **kw}
        h.pub("event", e)
        return e
    await h.up(); await h.at(70)
    e = visit(1); await asyncio.sleep(1)
    h.check("text at once, to both phones", len(said()) == 2 and said()[0][0] == "Person · Driveway" and said()[0][3] is None, said())
    h.pub("driveway/visit", jpg); await asyncio.sleep(2)
    h.check("then the picture, same tag", len(said()) == 4 and said()[2][3] == f"/api/image_proxy/image.cctv_driveway_visit?v={e['id']}" and said()[2][2] == said()[0][2], said())
    h.pub("driveway/who", {"who": "unknown", "id": e["id"]}); await asyncio.sleep(2)
    h.check("nobody known: nothing is sent", len(said()) == 4)
    h.pub("driveway/who", {"who": "Sam", "id": e["id"]}); await asyncio.sleep(2)
    h.check("then the name", len(said()) == 6 and said()[4][0] == "Sam · Driveway", said())
    h.check("each phone its own, every visit by itself", [x[0] for x in h.sent[:2]] == ["mobile_app_a", "mobile_app_b"] and all(x[1]["phone"] == f"notify.{x[0]}" and x[1]["group"] == x[1]["tag"] == f"cctv-{e['id']}"
        and x[1]["clickAction"] == f"/camera-visit/cctv-{e['id']}?phone=notify.{x[0]}" for x in h.sent[:2]), h.sent[:2])
    h.hass.bus.async_fire("mobile_app_notification_cleared", {"tag": f"cctv-{e['id']}", "phone": "notify.mobile_app_a"}); await asyncio.sleep(1)
    h.check("swiped away on one phone: only that one is told", len(said()) == 7 and said()[6][1] == "clear_notification" and h.sent[-1][0] == "mobile_app_a", said()[6:])
    h.pub("driveway/who", {"who": "Sam, Alex", "id": e["id"]}); await asyncio.sleep(2)
    h.check("  it stays away there, the other phone gets the next step", len(said()) == 8 and said()[7][0] == "Sam, Alex · Driveway" and h.sent[-1][0] == "mobile_app_b", said()[6:])
    h.hass.bus.async_fire("cctv_message_tapped", {"tag": f"cctv-{e['id']}"}); await asyncio.sleep(1)
    h.check("a message that does not say its phone: also gone on the other", len(said()) == 9 and h.sent[-1][0] == "mobile_app_b", said()[7:])
    e = visit(2, "alley", n=2); await asyncio.sleep(1); h.check("two people", said()[-1][0] == "2 people · Alley", said()[-1])
    n = len(said()); await asyncio.sleep(8); h.check("no picture came: the text stays, nothing more", len(said()) == n)
    n = len(said()); visit(3, "alley", "vehicle"); await asyncio.sleep(1); h.check("kinds: vehicles were not chosen", len(said()) == n)
    await h.do("input_select.select_option", entity_id="input_select.house_mode", option="off"); visit(4); await asyncio.sleep(1); h.check("quiet: no message", len(said()) == n)
    visit(5, test=True); await asyncio.sleep(1); h.check("a test message comes all the same", len(said()) == n + 2 and said()[-1][0] == "TEST · Person · Driveway", said()[n:])
    await h.do("input_select.select_option", entity_id="input_select.house_mode", option="home")
    n = len(said()); h.pub("event", "rubbish"); h.pub("event", {"id": "x"}); h.pub("event", {"id": "x-1-person", "cam": "alley", "kind": "person", "t": time.time() - 100, "boxes": []}); await asyncio.sleep(1)
    h.check("rubbish and old events are ignored", len(said()) == n)
    await h.do("switch.turn_off", entity_id="switch.camera_detection_own_detection"); visit(6); await asyncio.sleep(1); h.check("switched to the cameras' own detection: no message", len(said()) == n)


async def other_house(h):
    """New code only: two cameras somebody else has, set up without YAML; Reolink's sensors are found by themselves; settings page, reload, cameras added and removed."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    hass = h.hass
    mqtt_entry = hass.config_entries.async_entries("mqtt")[0]
    ents, devs = er.async_get(hass), dr.async_get(hass)
    for name in ("Front Door", "barn"):  # the Reolink integration's entities, as its registry holds them
        d = devs.async_get_or_create(config_entry_id=mqtt_entry.entry_id, identifiers={("reolink", name)}, name=name)
        for kind in ("person", "linger_person"):
            e = ents.async_get_or_create("binary_sensor", "reolink", f"nvr_{name}_{kind}", device_id=d.id, translation_key=kind, suggested_object_id=f"x_{name}_{kind}")
            hass.states.async_set(e.entity_id, "off")
    flow = await hass.config_entries.flow.async_init("cctv_detection", context={"source": "user"})
    h.check("settings page", flow["type"] == "form", flow)
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {"phones": ["notify.mobile_app_a"], "kinds": ["person"]})
    h.check("set up", done["type"] == "create_entry", done)
    await hass.async_block_till_done(); await asyncio.sleep(3)
    again = await hass.config_entries.flow.async_init("cctv_detection", context={"source": "user"})
    h.check("only once", again["type"] == "abort", again)
    entry = hass.config_entries.async_entries("cctv_detection")[0]
    safe = lambda: hass.data["cctv_detection"]["failsafe"]
    have = sorted(e.entity_id for e in ents.entities.values() if e.platform == "cctv_detection")
    print(have)
    h.check("entities for its own cameras", len(have) == 6, have)
    h.check("Reolink's person sensors found by the camera's name", {n: c.fallback for n, c in safe().cams.items()} == {"frontdoor": "binary_sensor.x_front_door_person", "barn": "binary_sensor.x_barn_person"}, {n: c.fallback for n, c in safe().cams.items()})
    person = lambda cam: h.state(ents.async_get_entity_id("binary_sensor", "cctv_detection", f"cctv_detection_{cam}_person"))
    hass.states.async_set("binary_sensor.x_barn_person", "on"); await asyncio.sleep(1); h.check("before the detection runs, Reolink decides", person("barn") == "on", person("barn"))
    hass.states.async_set("binary_sensor.x_barn_person", "off"); await asyncio.sleep(1); h.check("and off again", person("barn") == "off")
    await h.up(); await asyncio.sleep(66)
    h.check("in charge after a minute", safe().in_charge == "own trigger", safe().in_charge)
    r = await (await hass.helpers_client.get("/api/cctv_detection/house")).json() if hasattr(hass, "helpers_client") else hass.data["cctv_detection"]["entities"]()
    h.check("the panel is told the switch and the sensor, and nothing of our house", set(r) == {"wanted", "in_charge"} and all(r.values()), r)
    h.pub("house", {"cameras": [{"name": c, "wide": False, "small": [640, 360], "vehicles": False, "faces": False} for c in ("frontdoor", "barn", "attic")]}, True)
    h.cams.append("attic"); await h.up("attic"); await asyncio.sleep(3)
    h.check("a new camera has its entities at once", person("attic") == "off" and safe().in_charge == "own trigger on 2 of 3", [person("attic"), safe().in_charge])
    await h.do("switch.turn_off", entity_id=r["wanted"]); await asyncio.sleep(10); h.check("switched off: Reolink decides", safe().in_charge == "Reolink", safe().in_charge)
    page = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(page["flow_id"], {"phones": ["notify.mobile_app_b"], "kinds": ["person", "vehicle"], "quiet_entity": "input_select.house_mode", "quiet_states": "off, night"})
    await hass.async_block_till_done(); await asyncio.sleep(3)
    h.check("settings changed: loaded again with them", entry.options["quiet"] == {"entity": "input_select.house_mode", "states": ["off", "night"]} and entry.state.value == "loaded", entry.options)
    h.check("the switch is still off after loading again", not safe().wanted)
    h.check("no listener left behind", len(safe().listeners) == 8 and len(safe().new_cameras) == 1, [len(safe().listeners), len(safe().new_cameras)])
    ok = await hass.config_entries.async_unload(entry.entry_id); h.check("can be unloaded", ok and "cctv_detection" not in hass.data)
    ok = await hass.config_entries.async_remove(entry.entry_id); h.check("and removed", not hass.config_entries.async_entries("cctv_detection"))


async def after_restart(h):
    """New code only: a failure that was not dismissed before Home Assistant restarted."""
    kept = [x[2] for x in h.out if x[1] == "kept message"]
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as all_
    n = all_(h.hass)
    h.check("the open failure is shown again", "cctv_trigger_failed" in n and "1 Jan 12:00 all cameras" in n["cctv_trigger_failed"]["message"], n)
    await h.up(); await h.at(75)
    h.check("works again: says so", any(x[1] == "message" and x[2][0] == "Camera detection works again" for x in h.out), h.out)
    h.check("the failure stays until dismissed", "cctv_trigger_failed" in all_(h.hass))
    await h.do("persistent_notification.dismiss", notification_id="cctv_trigger_failed"); await asyncio.sleep(2)
    h.check("dismissed: forgotten", h.hass.data["cctv_detection"]["failsafe"].kept["open"] == [])


async def discovered(h):
    """New code only: the detection is heard on the broker, Home Assistant offers it by itself, one click sets it up; afterwards it is not offered again."""
    hass = h.hass
    mine = lambda: [f for f in hass.config_entries.flow.async_progress() if f["handler"] == "cctv_detection"]
    for _ in range(30):
        if mine():
            break
        await asyncio.sleep(2)
    h.check("offered by itself", len(mine()) == 1 and mine()[0]["context"]["source"] == "mqtt", hass.config_entries.flow.async_progress())
    h.check("says how many cameras", mine()[0]["context"]["title_placeholders"]["name"] == "Camera detection (2 cameras)", mine()[0]["context"])
    done = await hass.config_entries.flow.async_configure(mine()[0]["flow_id"], {"phones": [], "kinds": ["person"]})
    h.check("one click", done["type"] == "create_entry", done)
    await hass.async_block_till_done(); await asyncio.sleep(3)
    h.check("its cameras are there", list(hass.data["cctv_detection"]["failsafe"].cams) == ["frontdoor", "barn"])
    h.pub("house", {"cameras": [{"name": c, "wide": False, "small": [640, 360], "vehicles": False, "faces": False} for c in ("frontdoor", "barn", "attic")]}, True); await asyncio.sleep(4)
    h.check("not offered again when a camera is added", not mine() and len(hass.config_entries.async_entries("cctv_detection")) == 1, mine())


async def chosen(h):
    """New code only: the phones and the stacking chosen in the panel, without a new start; the page of a visit for somebody who is no administrator."""
    from datetime import timedelta
    import aiohttp
    hass, base = h.hass, "http://127.0.0.1:8123/api/cctv_detection/"
    flow = await hass.config_entries.flow.async_init("cctv_detection", context={"source": "user"})
    await hass.config_entries.flow.async_configure(flow["flow_id"], {"phones": [], "kinds": ["person"]})
    await hass.async_block_till_done(); await asyncio.sleep(3); await h.up()
    entry, first = hass.config_entries.async_entries("cctv_detection")[0], hass.data["cctv_detection"]["failsafe"]
    async def token(group):
        u = await hass.auth.async_create_user(group, group_ids=[group])
        return hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(u, client_id="http://test", access_token_expiration=timedelta(minutes=30)))
    boss, guest = await token("system-admin"), await token("system-users")
    def visit(i):
        e = {"id": f"frontdoor-{int(time.time())}-person{i}", "cam": "frontdoor", "kind": "person", "t": round(time.time(), 2), "score": .9, "boxes": [[.1, .1, .2, .5]], "sent": time.time()}
        h.pub("event", e); return e
    async with aiohttp.ClientSession() as web:
        async def ask(who, path, body=None):
            async with web.request("GET" if body is None else "POST", base + path, headers={"Authorization": f"Bearer {who}"}, json=body) as r:
                return r.status, await r.json() if r.content_type == "application/json" else None
        c, d = await ask(guest, "house"); h.check("nobody chosen yet", c == 200 and d["phones"] == [] and d["group"] is False and d["yaml"] == [], d)
        visit(1); await asyncio.sleep(1); h.check("nobody chosen: nothing is sent", not h.sent)
        c, _ = await ask(guest, "messages/settings", {"phones": ["notify.mobile_app_a"]}); h.check("only administrators choose", c == 401 and entry.options["phones"] == [], c)
        c, _ = await ask(boss, "messages/settings", {"phones": ["notify.something_else"]}); h.check("only phones", c == 400 and entry.options["phones"] == [], c)
        c, _ = await ask(boss, "messages/settings", {"phones": ["notify.mobile_app_b", "notify.mobile_app_a"]}); await asyncio.sleep(1)
        h.check("two phones chosen", c == 200 and entry.options["phones"] == ["notify.mobile_app_a", "notify.mobile_app_b"] and entry.options["kinds"] == ["person"], entry.options)
        h.check("without a new start", hass.data["cctv_detection"]["failsafe"] is first)
        e = visit(2); await asyncio.sleep(1); h.check("both get it", [x[0] for x in h.sent] == ["mobile_app_a", "mobile_app_b"], h.sent)
        heard = []; hass.bus.async_listen("cctv_message_tapped", lambda x: heard.append(x.data))
        c, _ = await ask(guest, "messages/tapped", {"tag": f"cctv-{e['id']}", "phone": "notify.mobile_app_b"}); await asyncio.sleep(1)
        h.check("opened by somebody without rights: removed on that phone", c == 200 and heard == [{"tag": f"cctv-{e['id']}", "phone": "notify.mobile_app_b"}] and len(h.sent) == 3 and h.sent[-1][0] == "mobile_app_b" and h.sent[-1][2] == "clear_notification", [c, heard, h.sent[2:]])
        c, _ = await ask(guest, "messages/tapped", {"tag": "<x>"}); h.check("rubbish is refused", c == 400 and len(heard) == 1, c)
        codes = [(await ask(guest, p))[0] for p in ("faces", "area/frontdoor", "face/x")]; h.check("faces and areas stay for administrators", codes == [401] * 3, codes)
        codes = [(await ask(guest, p))[0] for p in ("live/nobody", "clip/nobody?from=1&to=9", "ask/nothing")]; h.check("the page of a visit does not", codes == [404] * 3, codes)
        c, _ = await ask(boss, "messages/settings", {"group": True}); visit(3); await asyncio.sleep(1)
        h.check("one stack", c == 200 and [x[1]["group"] for x in h.sent[3:]] == ["cctv", "cctv"], h.sent[3:])
        panels = hass.data["frontend_panels"]; a, b = panels["camera-detection"], panels["camera-visit"]
        h.check("the panel for administrators, the visit for everybody and not in the sidebar", a.require_admin and not b.require_admin and a.sidebar_title and not b.sidebar_title)
        word = []; h.b.heard.append(lambda t, p: word.append(p) if t.endswith("/reolink-messages/set") else None)
        c, _ = await ask(boss, "messages/settings", {"phones": []}); await asyncio.sleep(1)
        h.check("the last phone taken off: Reolink's own come again", c == 200 and [x if isinstance(x, str) else x.decode() for x in word] == ["ON"], word)
        n = len(h.sent); visit(4); await asyncio.sleep(1); h.check("and nothing of ours", len(h.sent) == n)
        async with web.get("http://127.0.0.1:8123/cctv_detection/panel") as r: h.check("the page itself", r.status == 200)
    await hass.config_entries.async_reload(entry.entry_id); await asyncio.sleep(3)
    h.check("loaded again: still two pages, choice kept", {"camera-detection", "camera-visit"} <= set(hass.data["frontend_panels"]) and entry.options["group"] is True and entry.state.value == "loaded", entry.options)
