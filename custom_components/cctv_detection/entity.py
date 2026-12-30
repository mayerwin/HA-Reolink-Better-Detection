"""What the entities of failsafe.py have in common."""
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .options import DOMAIN


class SafeEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, safe, key, cam=None):
        self.safe, self.cam = safe, cam
        self._attr_translation_key = key
        self._attr_unique_id = f"{DOMAIN}_{cam}_{key}" if cam else f"{DOMAIN}_{key}"
        if cam:
            self._attr_translation_placeholders = {"camera": cam.capitalize()}
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, "failsafe")}, name="Camera detection")
        self.was = None

    def now(self):
        """(state, attributes): written only when it changed."""
        raise NotImplementedError

    async def async_added_to_hass(self):
        self.safe.listeners.append(self.look)
        self.async_on_remove(lambda: self.safe.listeners.remove(self.look))

    def look(self):
        if (n := self.now()) != self.was:
            self.was = n
            self.async_write_ha_state()
