"""OpenSearch index creation must default to single-node-safe replicas (0).

Without ``settings.number_of_replicas = 0``, OpenSearch defaults every new
index to 1 replica shard, leaving a single-node deployment permanently ``yellow``
with unassigned shards.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.config import Settings
from app.storage.opensearch import OpenSearchStore


class _FakeIndices:
    def __init__(self) -> None:
        self.created: list[tuple[str, dict[str, Any]]] = []

    async def exists(self, index: str) -> bool:
        return False

    async def create(self, index: str, body: dict[str, Any]) -> None:
        self.created.append((index, body))


class _FakeOpenSearch:
    def __init__(self) -> None:
        self.indices = _FakeIndices()


def test_default_opensearch_replicas_is_zero() -> None:
    assert Settings().OPENSEARCH_NUMBER_OF_REPLICAS == 0


@pytest.mark.asyncio
async def test_initialize_sets_zero_replicas_by_default() -> None:
    client = _FakeOpenSearch()
    store = OpenSearchStore(client)  # type: ignore[arg-type]

    await store.initialize()

    assert len(client.indices.created) == 2
    for _index, body in client.indices.created:
        settings = body.get("settings") or {}
        assert settings.get("number_of_shards") == 1
        assert settings.get("number_of_replicas") == 0


@pytest.mark.asyncio
async def test_initialize_honors_explicit_replica_count() -> None:
    client = _FakeOpenSearch()
    store = OpenSearchStore(client, number_of_replicas=1)  # type: ignore[arg-type]

    await store.initialize()

    assert len(client.indices.created) == 2
    for _index, body in client.indices.created:
        assert (body.get("settings") or {}).get("number_of_replicas") == 1
