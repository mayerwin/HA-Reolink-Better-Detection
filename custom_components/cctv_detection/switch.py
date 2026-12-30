"""Our detection or the cameras' own: the integration's own switch, for houses that do not name an entity of theirs ("wanted" in options.py)."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import SafeEntity
from .options import DOMAIN


async def async_setup_entry(hass, entry, add):
    safe = hass.data[DOMAIN]["failsafe"]
    if not safe.wanted_id:
        add([Wanted(safe, "wanted")])


class Wanted(SafeEntity, SwitchEntity, RestoreEntity):
    _attr_icon = "mdi:shield-star"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        if (old := await self.async_get_last_state()) and old.state == STATE_OFF:
            self.safe.set_wanted(False)

    def now(self):
        return self.safe.own_wanted

    @property
    def is_on(self):
        return self.safe.own_wanted

    async def async_turn_on(self, **kw):
        self.safe.set_wanted(True)

    async def async_turn_off(self, **kw):
        self.safe.set_wanted(False)
