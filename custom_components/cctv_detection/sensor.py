"""Who decides on the cameras: own trigger, Reolink, or own trigger on some of them."""
from homeassistant.components.sensor import SensorEntity

from .entity import SafeEntity
from .options import DOMAIN


async def async_setup_entry(hass, entry, add):
    add([InCharge(hass.data[DOMAIN]["failsafe"], "in_charge")])


class InCharge(SafeEntity, SensorEntity):
    _attr_icon = "mdi:shield-star"

    def now(self):
        return self.safe.in_charge

    @property
    def native_value(self):
        return self.safe.in_charge
