"""Compose wiring checks for MISP push and TAXII/feed settings.

``docker-compose.yml`` has no ``env_file`` directive, so any ``.env`` setting
not explicitly listed in a service's ``environment:`` block never reaches that
container. Specifically:

1. ``services/api`` owns outbound STIX -> MISP push (``MISP_URL``,
   ``MISP_API_KEY``, ``MISP_VERIFY_SSL``, ``MISP_PUSH_*``), but Compose only
   forwarded ``MISP_*`` to ``threatintel``.
2. ``services/threatintel`` requires ``TAXII_API_ROOT`` and
   ``TAXII_COLLECTION_IDS`` (alongside ``TAXII_URL``) to register a TAXII 2.1
   polling job, plus configurable poll intervals.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _env_keys(service_cfg: dict) -> set[str]:
    env = service_cfg.get("environment") or {}
    if isinstance(env, dict):
        return set(env)
    return {str(item).split("=", 1)[0] for item in env}


def test_compose_delivers_misp_push_settings_to_api() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    api_env = _env_keys(compose["services"]["api"])

    expected = {
        "MISP_URL",
        "MISP_API_KEY",
        "MISP_VERIFY_SSL",
        "MISP_PUSH_AUTO",
        "MISP_PUSH_DEFAULT_DISTRIBUTION",
        "MISP_PUSH_DEFAULT_THREAT_LEVEL",
        "MISP_PUSH_DEFAULT_ANALYSIS",
        "MISP_PUSH_TIMEOUT_SECONDS",
    }
    missing = sorted(expected - api_env)
    assert not missing, f"api service in docker-compose.yml is missing MISP push settings: {missing}"


def test_compose_delivers_taxii_and_feed_poll_settings_to_threatintel() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    ti_env = _env_keys(compose["services"]["threatintel"])

    expected = {
        "TAXII_URL",
        "TAXII_API_ROOT",
        "TAXII_COLLECTION_IDS",
        "TAXII_POLL_INTERVAL",
        "MISP_POLL_INTERVAL",
        "OTX_BASE_URL",
        "OTX_POLL_INTERVAL",
        "CISA_KEV_POLL_INTERVAL",
    }
    missing = sorted(expected - ti_env)
    assert not missing, f"threatintel service in docker-compose.yml is missing feed settings: {missing}"


def test_compose_delivers_threatintel_token_to_enrichment() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    enrichment_env = _env_keys(compose["services"]["enrichment"])

    assert "PRAHARI_THREATINTEL_SERVICE_TOKEN" in enrichment_env, (
        "enrichment service calls threatintel /api/v1/iocs/search and must receive "
        "PRAHARI_THREATINTEL_SERVICE_TOKEN so it matches threatintel's fail-closed gate"
    )
