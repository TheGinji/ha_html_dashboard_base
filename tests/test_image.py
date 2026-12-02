"""Tests voor image(): het plaatje van een image- of camera-entiteit, alleen lezen."""

from __future__ import annotations

import base64
import sys
import types
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.image import ImageEntity
from homeassistant.components.image.const import DATA_COMPONENT as IMAGE_COMPONENT
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.html_dashboard_base import api
from custom_components.html_dashboard_base.const import (
    CONF_DASHBOARD_ID,
    CONF_ENTITIES,
    CONF_PANEL_URL,
    CONF_TITLE,
    DOMAIN,
    MAX_IMAGE_BYTES,
)

FETCH = "custom_components.html_dashboard_base.api._fetch_image"
IMAGE_ENTITIES = ["image.kaart", "camera.oprit", "light.keuken", "sensor.buiten"]
PNG = b"\x89PNG\r\n\x1a\n" + b"kaart"


def make_connection() -> MagicMock:
    connection = MagicMock()
    connection.subscriptions = {}
    connection.context.return_value = Context(user_id="user-1")
    return connection


def msg(entry: MockConfigEntry | str, entity_id: str) -> dict[str, Any]:
    entry_id = entry if isinstance(entry, str) else entry.entry_id
    return {
        "id": 1,
        "type": f"{DOMAIN}/image",
        "entry_id": entry_id,
        "entity_id": entity_id,
    }


@pytest.fixture
async def image_entry(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> MockConfigEntry:
    """Een dashboard met een image-entiteit, een camera, een lamp en een sensor."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kaart",
        version=2,
        data={CONF_DASHBOARD_ID: "kaart", CONF_PANEL_URL: "dashboard-kaart"},
        options={CONF_TITLE: "Kaart", CONF_ENTITIES: list(IMAGE_ENTITIES)},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
def components(hass: HomeAssistant) -> None:
    """Doe alsof de image- en camera-integratie geladen zijn."""
    hass.config.components.update(("image", "camera"))


async def call(
    hass: HomeAssistant, entry: MockConfigEntry | str, entity_id: str
) -> MagicMock:
    connection = make_connection()
    api.ws_image(hass, connection, msg(entry, entity_id))
    await hass.async_block_till_done(wait_background_tasks=True)
    return connection


async def test_image_returns_base64(
    hass: HomeAssistant, image_entry: MockConfigEntry, components: None
) -> None:
    """Het plaatje komt terug als tekst (base64) met het soort afbeelding erbij."""
    with patch(FETCH, AsyncMock(return_value=("image/png", PNG))) as fetch:
        connection = await call(hass, image_entry, "image.kaart")

    fetch.assert_awaited_once_with(hass, "image.kaart")
    connection.send_result.assert_called_once_with(
        1, {"content_type": "image/png", "data": base64.b64encode(PNG).decode()}
    )
    connection.send_error.assert_not_called()


async def test_image_camera_is_allowed(
    hass: HomeAssistant, image_entry: MockConfigEntry, components: None
) -> None:
    """Ook een camera mag, voor een momentopname."""
    with patch(FETCH, AsyncMock(return_value=("image/jpeg", b"\xff\xd8jpg"))):
        connection = await call(hass, image_entry, "camera.oprit")

    assert connection.send_result.call_args.args[1]["content_type"] == "image/jpeg"


async def test_image_content_type_is_cleaned_up(
    hass: HomeAssistant, image_entry: MockConfigEntry, components: None
) -> None:
    """Hoofdletters en extra delen achter de punt-komma tellen niet mee."""
    with patch(FETCH, AsyncMock(return_value=("Image/PNG; charset=binary", PNG))):
        connection = await call(hass, image_entry, "image.kaart")

    assert connection.send_result.call_args.args[1]["content_type"] == "image/png"


@pytest.mark.parametrize(
    "entity_id",
    [
        "image.geheim",  # niet in de lijst van dit dashboard
        "light.keuken",  # wel in de lijst, maar geen image of camera
        "sensor.buiten",
        "image",  # geen geldig entiteits-id
    ],
)
async def test_image_not_allowed(
    hass: HomeAssistant,
    image_entry: MockConfigEntry,
    components: None,
    entity_id: str,
) -> None:
    """Alleen image- en camera-entiteiten uit de lijst van dit dashboard."""
    with patch(FETCH, AsyncMock(return_value=("image/png", PNG))) as fetch:
        connection = await call(hass, image_entry, entity_id)

    fetch.assert_not_awaited()
    connection.send_result.assert_not_called()
    assert connection.send_error.call_args.args[1] == "not_allowed"


async def test_image_other_dashboard_cannot_read_it(
    hass: HomeAssistant,
    image_entry: MockConfigEntry,
    second_entry: MockConfigEntry,
    components: None,
) -> None:
    """Het tweede dashboard heeft image.kaart niet in zijn lijst, dus krijgt het niets."""
    with patch(FETCH, AsyncMock(return_value=("image/png", PNG))) as fetch:
        connection = await call(hass, second_entry, "image.kaart")

    fetch.assert_not_awaited()
    assert connection.send_error.call_args.args[1] == "not_allowed"


async def test_image_unknown_dashboard(
    hass: HomeAssistant, image_entry: MockConfigEntry, components: None
) -> None:
    """Een dashboard dat niet bestaat heeft geen lijst, dus mag niets."""
    with patch(FETCH, AsyncMock(return_value=("image/png", PNG))) as fetch:
        connection = await call(hass, "bestaat-niet", "image.kaart")

    fetch.assert_not_awaited()
    assert connection.send_error.call_args.args[1] == "not_allowed"


async def test_image_integration_not_loaded(
    hass: HomeAssistant, image_entry: MockConfigEntry
) -> None:
    """Is de image-integratie niet geladen, dan is er gewoon geen afbeelding."""
    with patch(FETCH, AsyncMock(return_value=("image/png", PNG))) as fetch:
        connection = await call(hass, image_entry, "image.kaart")

    fetch.assert_not_awaited()
    assert connection.send_error.call_args.args[1] == "no_image"


async def test_image_not_available(
    hass: HomeAssistant, image_entry: MockConfigEntry, components: None
) -> None:
    """Geeft Home Assistant geen plaatje (entiteit weg, time-out), dan is dat een nette fout."""
    with patch(FETCH, AsyncMock(side_effect=HomeAssistantError("weg"))):
        connection = await call(hass, image_entry, "image.kaart")

    connection.send_result.assert_not_called()
    assert connection.send_error.call_args.args[1] == "no_image"


@pytest.mark.parametrize("content_type", ["image/svg+xml", "text/html", ""])
async def test_image_refuses_other_types(
    hass: HomeAssistant,
    image_entry: MockConfigEntry,
    components: None,
    content_type: str,
) -> None:
    """Alleen png, jpeg, gif en webp. Een svg of een webpagina gaat niet door."""
    with patch(FETCH, AsyncMock(return_value=(content_type, b"<svg/>"))):
        connection = await call(hass, image_entry, "image.kaart")

    connection.send_result.assert_not_called()
    assert connection.send_error.call_args.args[1] == "bad_type"


async def test_image_size_limit(
    hass: HomeAssistant, image_entry: MockConfigEntry, components: None
) -> None:
    """Precies de grens mag, één byte meer niet."""
    with patch(FETCH, AsyncMock(return_value=("image/png", b"x" * MAX_IMAGE_BYTES))):
        ok = await call(hass, image_entry, "image.kaart")
    with patch(
        FETCH, AsyncMock(return_value=("image/png", b"x" * (MAX_IMAGE_BYTES + 1)))
    ):
        too_big = await call(hass, image_entry, "image.kaart")

    ok.send_error.assert_not_called()
    assert ok.send_result.call_args.args[1]["content_type"] == "image/png"
    too_big.send_result.assert_not_called()
    assert too_big.send_error.call_args.args[1] == "too_big"


class FakeImage(ImageEntity):
    """Een echte image-entiteit, zoals een stofzuiger die voor zijn kaart heeft."""

    _attr_name = "Kaart"
    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass)
        self._attr_image_last_updated = dt_util.utcnow()

    def image(self) -> bytes | None:
        return PNG


async def test_image_from_a_real_image_entity(
    hass: HomeAssistant, image_entry: MockConfigEntry
) -> None:
    """Met de echte image-integratie van Home Assistant, zonder iets na te bootsen."""
    assert await async_setup_component(hass, "image", {})
    await hass.data[IMAGE_COMPONENT].async_add_entities([FakeImage(hass)])
    await hass.async_block_till_done()
    assert hass.states.get("image.kaart") is not None

    connection = await call(hass, image_entry, "image.kaart")

    connection.send_error.assert_not_called()
    assert connection.send_result.call_args.args[1] == {
        "content_type": "image/png",
        "data": base64.b64encode(PNG).decode(),
    }


async def test_image_real_image_entity_missing(
    hass: HomeAssistant, image_entry: MockConfigEntry
) -> None:
    """Staat de entiteit in de lijst maar bestaat hij niet (meer), dan is er geen afbeelding."""
    assert await async_setup_component(hass, "image", {})

    connection = await call(hass, image_entry, "image.kaart")

    connection.send_result.assert_not_called()
    assert connection.send_error.call_args.args[1] == "no_image"


async def test_image_camera_uses_the_camera_integration(
    hass: HomeAssistant, image_entry: MockConfigEntry, components: None
) -> None:
    """Voor een camera vraagt de integratie de momentopname bij de camera-integratie.

    De camera-integratie zelf is in de testomgeving niet te laden, dus daar komt een
    stand-in voor in de plaats.
    """
    snapshot = MagicMock(content_type="image/jpeg", content=b"\xff\xd8jpg")
    camera = types.ModuleType("homeassistant.components.camera")
    camera.async_get_image = AsyncMock(return_value=snapshot)
    with patch.dict(sys.modules, {"homeassistant.components.camera": camera}):
        content_type, content = await api._fetch_image(hass, "camera.oprit")

    camera.async_get_image.assert_awaited_once_with(hass, "camera.oprit")
    assert (content_type, content) == ("image/jpeg", b"\xff\xd8jpg")
