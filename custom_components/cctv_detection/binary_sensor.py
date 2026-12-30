"""Per camera: who an alarm listens to, and whether our detection is in charge (failsafe.py)."""
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory

from .entity import SafeEntity
from .options import DOMAIN


async def async_setup_entry(hass, entry, add):
    safe = hass.data[DOMAIN]["failsafe"]
    new = lambda names: add([k(safe, key, n) for n in names for k, key in ((Person, "person"), (InCharge, "in_charge"))])
    safe.new_cameras.append(new)
    entry.async_on_unload(lambda: safe.new_cameras.remove(new))


class Camera(SafeEntity, BinarySensorEntity):
    @property
    def available(self):
        return self.cam in self.safe.cams


class Person(Camera):
    """On while somebody moves there, by our detection or, while that is not alive, by the camera's own."""
    _attr_device_class = BinarySensorDeviceClass.MOTION
    _attr_icon = "mdi:walk"

    def now(self):
        c = self.safe.cams.get(self.cam)
        return c and (self.safe.person(c), self.safe.source(c))

    @property
    def is_on(self):
        c = self.safe.cams.get(self.cam)
        return self.safe.person(c) if c else None

    @property
    def extra_state_attributes(self):
        c = self.safe.cams.get(self.cam)
        return {"source": self.safe.source(c)} if c else None


class InCharge(Camera):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:shield-star"

    def now(self):
        c = self.safe.cams.get(self.cam)
        return c and c.charge

    @property
    def is_on(self):
        return self.now()
