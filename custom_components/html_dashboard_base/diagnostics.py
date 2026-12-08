"""Diagnostiek: wat nodig is om een probleem te vinden, zonder privégegevens.

Te downloaden via Instellingen, Apparaten en diensten, Dashboard Base, de drie puntjes bij het
dashboard, Diagnostiek downloaden. Er staat nooit iets uit de pagina zelf in: geen inhoud van het
HTML-bestand (ook de titel niet), geen standen van entiteiten en geen voorkeuren (zelfs geen namen).
"""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from . import DashboardBaseConfigEntry
from .const import (
    ALLOWED_DOMAINS,
    CONF_DASHBOARD_ID,
    CONF_ENTITIES,
    CONF_PANEL_URL,
    CONF_TITLE,
    DATA_PREFS,
    DOMAIN,
    IMAGE_DOMAINS,
    LEGACY_DASHBOARD_ID,
    MAX_DASHBOARDS,
    MAX_HTML_BYTES,
    MAX_IMAGE_BYTES,
    MAX_PREFS_CHARS,
)
from .util import html_file

# Onderdelen van Home Assistant waar Dashboard Base van afhangt of gebruik van maakt.
COMPONENTS = ("frontend", "panel_custom", "file_upload", "recorder", "image", "camera")


def _file_facts(path: Path) -> dict[str, Any]:
    """Grootte, datum en een korte vingerafdruk van het bestand, nooit de inhoud. Blokkerend."""
    if not path.is_file():
        return {"present": False}
    stat = path.stat()
    facts: dict[str, Any] = {
        "present": True,
        "size_bytes": stat.st_size,
        "max_bytes": MAX_HTML_BYTES,
        "modified_utc": datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(
            timespec="seconds"
        ),
    }
    try:
        facts["sha256_short"] = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    except OSError:
        facts["sha256_short"] = None
    return facts


def _entity_facts(hass: HomeAssistant, entity_ids: list[str]) -> list[dict[str, Any]]:
    """Per toegestane entiteit: bestaat hij, is hij beschikbaar en wat mag het dashboard ermee.

    Er komt bewust geen stand of kenmerk in, alleen of de entiteit er is.
    """
    facts = []
    for entity_id in sorted(set(entity_ids)):
        domain = entity_id.split(".", 1)[0]
        state = hass.states.get(entity_id)
        facts.append(
            {
                "entity_id": entity_id,
                "domain": domain,
                "exists": state is not None,
                "unavailable": state is not None and state.state == STATE_UNAVAILABLE,
                "can_call": domain in ALLOWED_DOMAINS,
                "can_image": domain in IMAGE_DOMAINS,
            }
        )
    return facts


def _prefs_chars(hass: HomeAssistant, entry_id: str) -> int:
    """Hoe groot de gedeelde voorkeuren zijn (compacte JSON). Alleen de omvang, niet de inhoud."""
    store = hass.data.get(DATA_PREFS)
    prefs = store.get(entry_id) if store is not None else {}
    if not prefs:
        return 0
    return len(json.dumps(prefs, separators=(",", ":"), ensure_ascii=False))


def _hints(
    hass: HomeAssistant,
    file: dict[str, Any],
    entities: list[dict[str, Any]],
    prefs_chars: int,
) -> list[str]:
    """Korte aanwijzingen voor wie de diagnostiek leest."""
    hints = []
    if not file["present"]:
        hints.append("No HTML file has been uploaded for this dashboard.")
    missing = [e["entity_id"] for e in entities if not e["exists"]]
    if missing:
        hints.append(
            "Allowed entities that do not exist in Home Assistant "
            f"(typo, removed or disabled): {len(missing)}."
        )
    unavailable = [e["entity_id"] for e in entities if e["unavailable"]]
    if unavailable:
        hints.append(f"Allowed entities that are unavailable right now: {len(unavailable)}.")
    needed = {e["domain"] for e in entities if e["can_image"]}
    not_loaded = sorted(d for d in needed if d not in hass.config.components)
    if not_loaded:
        hints.append(
            "Allowed image or camera entities, but this integration is not loaded: "
            + ", ".join(not_loaded)
            + "."
        )
    if prefs_chars > MAX_PREFS_CHARS * 0.9:
        hints.append("The shared preferences are almost full.")
    return hints


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: DashboardBaseConfigEntry
) -> dict[str, Any]:
    """De diagnostiek van één dashboard."""
    dashboard_id = entry.data.get(CONF_DASHBOARD_ID, LEGACY_DASHBOARD_ID)
    file = await hass.async_add_executor_job(_file_facts, html_file(hass, dashboard_id))
    entities = _entity_facts(hass, entry.options.get(CONF_ENTITIES, []))
    prefs_chars = _prefs_chars(hass, entry.entry_id)
    domains: dict[str, int] = {}
    for item in entities:
        domains[item["domain"]] = domains.get(item["domain"], 0) + 1

    return {
        "hints": _hints(hass, file, entities, prefs_chars),
        "dashboard": {
            "title": entry.options.get(CONF_TITLE),
            "dashboard_id": dashboard_id,
            "panel_url": entry.data.get(CONF_PANEL_URL),
            "entry_version": entry.version,
            "state": entry.state.value,
            "disabled_by": str(entry.disabled_by) if entry.disabled_by else None,
            "dashboards_total": len(hass.config_entries.async_entries(DOMAIN)),
            "dashboards_max": MAX_DASHBOARDS,
        },
        "html_file": file,
        "entities": {
            "count": len(entities),
            "per_domain": dict(sorted(domains.items())),
            "items": entities,
        },
        "shared_prefs": {"chars": prefs_chars, "max_chars": MAX_PREFS_CHARS},
        "limits": {
            "call_domains": sorted(ALLOWED_DOMAINS),
            "image_domains": sorted(IMAGE_DOMAINS),
            "image_max_bytes": MAX_IMAGE_BYTES,
        },
        "components_loaded": {name: name in hass.config.components for name in COMPONENTS},
    }
