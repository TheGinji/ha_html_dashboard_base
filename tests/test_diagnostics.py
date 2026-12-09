"""Tests voor de diagnostiek (Diagnostiek downloaden)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from unittest.mock import AsyncMock, MagicMock, patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.html_dashboard_base.const import (
    ALLOWED_DOMAINS,
    CONF_DASHBOARD_ID,
    CONF_ENTITIES,
    CONF_PANEL_URL,
    DATA_PREFS,
    DOMAIN,
    LEGACY_PANEL_URL,
)
from custom_components.html_dashboard_base.diagnostics import (
    COMPONENTS,
    async_get_config_entry_diagnostics,
)

from .helpers import ALLOWED, write_file

HTML = "<!doctype html><title>GEHEIME-TITEL</title><p>GEHEIME-INHOUD</p>"


def _loose_entry(options: dict, data: dict | None = None, **kwargs) -> MockConfigEntry:
    """Een dashboard dat niet geladen is: de diagnostiek moet ook dan werken."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Los",
        version=2,
        data=data if data is not None else {CONF_DASHBOARD_ID: "los", CONF_PANEL_URL: "los"},
        options=options,
        **kwargs,
    )


async def test_diagnostics_content(
    hass: HomeAssistant, setup_entry: MockConfigEntry, html_path: Path
) -> None:
    """Versie, bestand, entiteiten en voorkeuren staan erin, met de juiste getallen."""
    await write_file(hass, html_path, HTML)
    hass.states.async_set("light.keuken", "GEHEIME-STAND", {"friendly_name": "GEHEIME-NAAM"})
    hass.states.async_set("switch.tuin", STATE_UNAVAILABLE)
    prefs = hass.data[DATA_PREFS]
    await prefs.async_update(setup_entry.entry_id, {"geheime_sleutel": "GEHEIME-WAARDE"})

    result = await async_get_config_entry_diagnostics(hass, setup_entry)

    assert result["dashboard"] == {
        "title": "Dashboard",
        "dashboard_id": "dashboard",
        "panel_url": LEGACY_PANEL_URL,
        "entry_version": 2,
        "state": "loaded",
        "disabled_by": None,
        "dashboards_total": 1,
        "dashboards_max": 5,
    }

    raw = HTML.encode("utf-8")
    file = result["html_file"]
    assert file["present"] is True
    assert file["size_bytes"] == len(raw)
    assert file["max_bytes"] == 2_000_000
    assert file["sha256_short"] == hashlib.sha256(raw).hexdigest()[:12]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00", file["modified_utc"])

    # Gesorteerd op naam: light, scene, sensor, switch.
    assert result["entities"]["count"] == 4
    assert result["entities"]["per_domain"] == {"light": 1, "scene": 1, "sensor": 1, "switch": 1}
    assert result["entities"]["items"] == [
        {"entity_id": "light.keuken", "domain": "light", "exists": True,
         "unavailable": False, "can_call": True, "can_image": False},
        {"entity_id": "scene.weg", "domain": "scene", "exists": False,
         "unavailable": False, "can_call": True, "can_image": False},
        {"entity_id": "sensor.buiten", "domain": "sensor", "exists": False,
         "unavailable": False, "can_call": False, "can_image": False},
        {"entity_id": "switch.tuin", "domain": "switch", "exists": True,
         "unavailable": True, "can_call": True, "can_image": False},
    ]

    assert result["shared_prefs"] == {
        "chars": len(json.dumps({"geheime_sleutel": "GEHEIME-WAARDE"}, separators=(",", ":"))),
        "max_chars": 8000,
    }
    assert result["limits"]["call_domains"] == sorted(ALLOWED_DOMAINS)
    assert result["limits"]["image_domains"] == ["camera", "image"]
    assert result["limits"]["image_max_bytes"] == 2_000_000
    assert set(result["components_loaded"]) == set(COMPONENTS)
    assert result["components_loaded"]["frontend"] is True
    assert all(isinstance(v, bool) for v in result["components_loaded"].values())

    assert result["hints"] == [
        "Allowed entities that do not exist in Home Assistant (typo, removed or disabled): 2.",
        "Allowed entities that are unavailable right now: 1.",
    ]


async def test_diagnostics_contains_no_private_content(
    hass: HomeAssistant, setup_entry: MockConfigEntry, html_path: Path
) -> None:
    """Geen inhoud of titel van het bestand, geen standen en geen voorkeuren (ook geen namen)."""
    await write_file(hass, html_path, HTML)
    hass.states.async_set("light.keuken", "GEHEIME-STAND", {"friendly_name": "GEHEIME-NAAM"})
    await hass.data[DATA_PREFS].async_update(
        setup_entry.entry_id, {"geheime_sleutel": "GEHEIME-WAARDE"}
    )

    result = await async_get_config_entry_diagnostics(hass, setup_entry)
    dumped = json.dumps(result)  # moet ook zonder fouten naar JSON kunnen

    for marker in (
        "GEHEIME-TITEL",
        "GEHEIME-INHOUD",
        "GEHEIME-STAND",
        "GEHEIME-NAAM",
        "geheime_sleutel",
        "GEHEIME-WAARDE",
        "doctype",
    ):
        assert marker not in dumped


async def test_diagnostics_healthy_has_no_hints(
    hass: HomeAssistant, setup_entry: MockConfigEntry, html_path: Path
) -> None:
    """Alles aanwezig en beschikbaar: geen aanwijzingen."""
    await write_file(hass, html_path, HTML)
    for entity_id in ALLOWED:
        hass.states.async_set(entity_id, "on")

    result = await async_get_config_entry_diagnostics(hass, setup_entry)

    assert result["hints"] == []


async def test_diagnostics_without_file(
    hass: HomeAssistant, setup_entry: MockConfigEntry, html_path: Path
) -> None:
    """Zonder bestand: present is onwaar en er komt een aanwijzing."""
    result = await async_get_config_entry_diagnostics(hass, setup_entry)

    assert result["html_file"] == {"present": False}
    assert "No HTML file has been uploaded for this dashboard." in result["hints"]


async def test_diagnostics_unreadable_file(
    hass: HomeAssistant, setup_entry: MockConfigEntry, html_path: Path
) -> None:
    """Een bestand dat niet te lezen is: grootte en datum blijven, de vingerafdruk is leeg."""
    await write_file(hass, html_path, HTML)

    with patch.object(Path, "read_bytes", side_effect=OSError("kapot")):
        result = await async_get_config_entry_diagnostics(hass, setup_entry)

    assert result["html_file"]["present"] is True
    assert result["html_file"]["size_bytes"] == len(HTML.encode("utf-8"))
    assert result["html_file"]["sha256_short"] is None


async def test_diagnostics_image_entities_need_their_integration(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Een image- of camera-entiteit zonder geladen integratie krijgt een aanwijzing."""
    entry = _loose_entry({CONF_ENTITIES: ["image.kaart", "camera.deur", "light.a"]})
    entry.add_to_hass(hass)
    hass.states.async_set("image.kaart", "2026-12-01T10:00:00+00:00")

    result = await async_get_config_entry_diagnostics(hass, entry)

    items = {i["entity_id"]: i for i in result["entities"]["items"]}
    assert items["image.kaart"]["can_image"] is True
    assert items["image.kaart"]["can_call"] is False
    assert items["camera.deur"]["can_image"] is True
    assert items["light.a"]["can_image"] is False
    assert any(
        h == "Allowed image or camera entities, but this integration is not loaded: camera, image."
        for h in result["hints"]
    )
    assert result["components_loaded"]["image"] is False

    hass.config.components.update(("image", "camera"))
    result = await async_get_config_entry_diagnostics(hass, entry)

    assert not any("not loaded" in h for h in result["hints"])
    assert result["components_loaded"]["image"] is True
    assert result["components_loaded"]["camera"] is True


async def test_diagnostics_shared_prefs_almost_full(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Bijna vol (meer dan 90%) geeft een aanwijzing, ook hier zonder de inhoud te tonen."""
    await hass.data[DATA_PREFS].async_update(setup_entry.entry_id, {"x": "a" * 7700})

    result = await async_get_config_entry_diagnostics(hass, setup_entry)

    assert result["shared_prefs"]["chars"] > 7200
    assert "The shared preferences are almost full." in result["hints"]
    assert "a" * 50 not in json.dumps(result)


async def test_diagnostics_without_prefs_store(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Is de opslag van voorkeuren er niet, dan zijn het nul tekens."""
    hass.data.pop(DATA_PREFS)

    result = await async_get_config_entry_diagnostics(hass, setup_entry)

    assert result["shared_prefs"]["chars"] == 0


async def test_diagnostics_old_entry_and_defaults(hass: HomeAssistant, html_dir: Path) -> None:
    """Een oude instelling zonder gegevens en zonder lijst: standaardwaarden, geen fout."""
    entry = MockConfigEntry(domain=DOMAIN, title="Oud", version=1, data={}, options={})
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["dashboard"]["dashboard_id"] == "dashboard"
    assert result["dashboard"]["panel_url"] is None
    assert result["dashboard"]["title"] is None
    assert result["dashboard"]["state"] == "not_loaded"
    assert result["entities"] == {"count": 0, "per_domain": {}, "items": []}
    assert result["html_file"] == {"present": False}


async def test_diagnostics_counts_each_entity_once(hass: HomeAssistant) -> None:
    """Een entiteit die dubbel in de lijst staat telt één keer."""
    entry = _loose_entry({CONF_ENTITIES: ["light.a", "light.a", "light.b"]})
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["entities"]["count"] == 2
    assert result["entities"]["per_domain"] == {"light": 2}


async def test_diagnostics_disabled_entry(hass: HomeAssistant) -> None:
    """Een uitgeschakeld dashboard laat zien door wie."""
    entry = _loose_entry({CONF_ENTITIES: []}, disabled_by=ConfigEntryDisabler.USER)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["dashboard"]["disabled_by"] == "user"


async def test_diagnostics_counts_all_dashboards(
    hass: HomeAssistant, second_entry: MockConfigEntry
) -> None:
    """Met twee dashboards staat het aantal erbij."""
    result = await async_get_config_entry_diagnostics(hass, second_entry)

    assert result["dashboard"]["dashboards_total"] == 2
    assert result["dashboard"]["dashboard_id"] == "technisch"


async def test_diagnostics_download_via_home_assistant(
    hass: HomeAssistant,
    hass_client,
    panel_mocks: tuple[AsyncMock, MagicMock],
    html_path: Path,
    mock_entry: MockConfigEntry,
) -> None:
    """De echte weg: de knop Diagnostiek downloaden vraagt dit via het adres van Home Assistant."""
    # Eerst alles starten dat adressen registreert: na het maken van de client is de router dicht.
    assert await async_setup_component(hass, "websocket_api", {})
    assert await async_setup_component(hass, "diagnostics", {})
    client = await hass_client()
    hass.config.components.update(("frontend", "panel_custom", "file_upload"))
    hass.http.async_register_static_paths = AsyncMock()
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    await write_file(hass, html_path, HTML)

    response = await client.get(f"/api/diagnostics/config_entry/{mock_entry.entry_id}")

    assert response.status == 200
    body = await response.json()
    assert body["integration_manifest"]["domain"] == DOMAIN
    assert body["data"]["dashboard"]["dashboard_id"] == "dashboard"
    assert body["data"]["html_file"]["present"] is True
    assert body["data"]["entities"]["count"] == len(ALLOWED)
    assert "GEHEIME-INHOUD" not in json.dumps(body)
