"""Count sensors per account."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, SITES, VERSION, site_base
from .coordinator import PtCoordinator

DESCRIPTIONS = (
    SensorEntityDescription(key="wishlist", translation_key="wishlist", icon="mdi:heart",
                            state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="available", translation_key="available", icon="mdi:cart-check",
                            state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="cheaper", translation_key="cheaper", icon="mdi:tag-arrow-down",
                            state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="cart", translation_key="cart", icon="mdi:cart",
                            state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="ordered", translation_key="ordered", icon="mdi:truck-delivery",
                            state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="bought", translation_key="bought", icon="mdi:filmstrip-box-multiple",
                            state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="covers_pending", translation_key="covers_pending",
                            icon="mdi:image-sync", entity_registry_enabled_default=False),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: PtCoordinator = entry.runtime_data
    async_add_entities(PtSensor(coordinator, entry, d) for d in DESCRIPTIONS)


class PtSensor(CoordinatorEntity[PtCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: PtCoordinator, entry: ConfigEntry, description) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.unique_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
            name=entry.title,
            manufacturer=SITES[coordinator.site]["name"],
            entry_type=DeviceEntryType.SERVICE,
            sw_version=VERSION,
            configuration_url=site_base(coordinator.site),
        )

    @property
    def native_value(self) -> int | None:
        data = self.coordinator.data or {}
        return data.get(self.entity_description.key)
