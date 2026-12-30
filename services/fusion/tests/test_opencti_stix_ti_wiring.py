"""OpenCTI and STIX/TAXII feed hits must reach Fusion's confidence verdict.

``OpenCtiClient.extract_iocs`` emits ``source="opencti"`` and
``StixParser`` (used by ``handle_taxii_feed``) emits ``source="stix"``.
``services/enrichment`` forwards ``ioc.Source`` verbatim into
``EnrichmentSource.Name``. Without mappings in ``AlertEnricher._SOURCE_TO_TI_KEY``
and recognition in ``ConfidenceScorer._ti_contribution``, indicators ingested
from OpenCTI or TAXII 2.1 feeds are stored and searchable yet never contribute
to the ``threat_intel`` confidence factor.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from app.models.alert import AlertSeverity, FusedAlert, FusionDecision, RawAlert
from app.services.alert_enricher import AlertEnricher
from app.services.confidence import ConfidenceScorer, _ti_contribution


def _alert(**kwargs) -> RawAlert:
    return RawAlert(
        tenant_id=uuid4(),
        source="unit-test",
        title="Test alert",
        severity=AlertSeverity.MEDIUM,
        **kwargs,
    )


def _fused(alert: RawAlert, enrichments: dict) -> FusedAlert:
    return FusedAlert(
        id=alert.id,
        tenant_id=alert.tenant_id,
        incident_id=uuid4(),
        fusion_decision=FusionDecision.NEW_INCIDENT,
        alert=alert,
        anomaly_score=0.0,
        priority_score=0.0,
        enrichments=enrichments,
    )


def _enrichment_result(source_name: str, value: str = "203.0.113.66") -> dict:
    return {
        "value": value,
        "risk_score": 70.0,
        "malicious_votes": 0,
        "tags": ["ti-feed-match"],
        "sources": [{"name": source_name, "tier": "feed"}],
    }


def test_opencti_hit_is_a_positive_threat_intel_signal() -> None:
    contribution, value = _ti_contribution({"opencti": {"hit": True, "matches": ["203.0.113.66"]}})

    assert contribution > 0.0
    assert "OPENCTI" in value


@pytest.mark.parametrize("source_name", ["opencti", "OpenCTI", "OPENCTI"])
def test_enricher_maps_opencti_provider_onto_opencti_key(source_name: str) -> None:
    enricher = AlertEnricher(base_url="http://enrichment:8082")

    enrichments = enricher.to_enrichments([_enrichment_result(source_name)])

    assert enrichments["opencti"] == {"hit": True, "matches": ["203.0.113.66"]}
    assert "opencti" in enrichments["threat_intel"]["sources"]


@pytest.mark.parametrize("source_name", ["stix", "STIX", "taxii", "TAXII"])
def test_enricher_maps_stix_and_taxii_onto_taxii_key(source_name: str) -> None:
    enricher = AlertEnricher(base_url="http://enrichment:8082")

    enrichments = enricher.to_enrichments([_enrichment_result(source_name)])

    assert enrichments["taxii"] == {"hit": True, "matches": ["203.0.113.66"]}
    assert "taxii" in enrichments["threat_intel"]["sources"]


def test_opencti_match_raises_the_confidence_score_end_to_end() -> None:
    enricher = AlertEnricher(base_url="http://enrichment:8082")
    scorer = ConfidenceScorer()

    without = scorer.score(_fused(_alert(src_ip="203.0.113.66"), {}))
    with_hit = scorer.score(_fused(_alert(src_ip="203.0.113.66"), enricher.to_enrichments([_enrichment_result("opencti")])))

    assert with_hit.confidence_score > without.confidence_score
    factor = next(f for f in with_hit.confidence_rationale if f.factor == "threat_intel")
    assert factor.contribution > 0.0
    assert "OPENCTI" in factor.value


def test_stix_taxii_match_raises_the_confidence_score_end_to_end() -> None:
    enricher = AlertEnricher(base_url="http://enrichment:8082")
    scorer = ConfidenceScorer()

    without = scorer.score(_fused(_alert(src_ip="203.0.113.66"), {}))
    with_hit = scorer.score(_fused(_alert(src_ip="203.0.113.66"), enricher.to_enrichments([_enrichment_result("stix")])))

    assert with_hit.confidence_score > without.confidence_score
    factor = next(f for f in with_hit.confidence_rationale if f.factor == "threat_intel")
    assert factor.contribution > 0.0
    assert "TAXII" in factor.value
