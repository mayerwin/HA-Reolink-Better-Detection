"""The settings of the integration: from the page in Home Assistant (config_flow.py: phones, group, quiet), or all of them as `cctv_detection:` in the YAML configuration."""
import voluptuous as vol

from homeassistant.helpers import config_validation as cv

DOMAIN = "cctv_detection"
OPTIONS = {
    vol.Optional("failsafe"): cv.boolean,  # off: no entities of "who decides" and no failure messages (default on)
    vol.Optional("shadow"): cv.boolean,  # the entities only, nothing is sent: to compare with an older setup
    vol.Optional("wanted"): cv.entity_id,  # an entity that says whether our detection is wanted, instead of the integration's own switch
    vol.Optional("fallback"): {cv.string: cv.entity_id},  # camera -> its own person sensor, where the Reolink integration's is not the right one
    vol.Optional("alert"): [cv.service],  # who hears of failures: notify.* or a script that takes title, message, data. Default: the phones below
    vol.Optional("watcher"): cv.boolean,  # a second watcher (a watcher on another machine) visits guardian.py: tell when it does not come any more
    vol.Optional("phones"): [cv.service],  # phone messages for visits: notify.mobile_app_*. Not in YAML = chosen in the panel, Settings; the same for "group"
    vol.Optional("group"): cv.boolean,  # all messages stacked in one group on the phone. Default: every visit by itself
    vol.Optional("kinds"): [vol.In(["person", "vehicle"])],  # default: both
    vol.Optional("quiet"): {vol.Required("entity"): cv.entity_id, vol.Required("states"): [cv.string]},  # no messages for visits while it has one of these states
    # what the panel shows beside that, where the house has it
    vol.Optional("in_charge"): cv.entity_id,
    vol.Optional("mode"): cv.entity_id,  # the alarm's mode; states that begin with "armed" show the button Disarm
    vol.Optional("mode_disarmed"): cv.string,
    vol.Optional("disarm"): {vol.Required("action"): cv.service, vol.Optional("data"): dict},
    vol.Optional("at_once"): cv.entity_id,  # switch: alarm at once for somebody already in view when arming
    vol.Optional("messages"): cv.entity_id,  # the home's own switch for phone messages, where it sends them itself instead of "phones"
    vol.Optional("live"): {vol.Required("sub"): cv.string, vol.Required("main"): cv.string},  # go2rtc's websocket for smooth live video, {cam} = the camera
    vol.Optional("note"): cv.string,  # one more sentence while the cameras' own detection is chosen
}
SCHEMA = vol.Schema({DOMAIN: vol.Any(None, OPTIONS)}, extra=vol.ALLOW_EXTRA)
