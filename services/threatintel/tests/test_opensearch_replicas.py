"""The indicator indices must not ask for a copy that a single node cannot hold.

OpenSearch gives every new index one copy, which leaves a single node "yellow" for
good. A cluster with a second node keeps the copy, and an index from before the
setting existed is corrected when the service starts.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from app.config import Settings
from app.storage.opensearch import OpenSearchStore


class _FakeIndices:
    def __init__(self, existing: dict[str, str] | None = None, refuses: bool = False) -> None:
        self.existing, self.refuses = existing, refuses
        self.created: list[dict[str, Any]] = []
        self.updated: list[dict[str, Any]] = []

    async def exists(self, index: str) -> bool:
        return self.existing is not None

    async def create(self, index: str, body: dict[str, Any]) -> None:
        self.created.append(body)

    async def get_settings(self, index: str) -> dict[str, Any]:
        return {index: {"settings": {"index": self.existing}}}

    async def put_settings(self, index: str, body: dict[str, Any]) -> None:
        if self.refuses:
            raise RuntimeError("forbidden")
        self.updated.append(body["index"])


async def _start(replicas: int | None, existing: dict[str, str] | None = None, refuses: bool = False) -> _FakeIndices:
    indices = _FakeIndices(existing, refuses)
    client: Any = SimpleNamespace(indices=indices)
    await OpenSearchStore(client, number_of_replicas=replicas).initialize()
    return indices


AUTO = {"auto_expand_replicas": "0-1"}


@pytest.mark.parametrize(("value", "expected"), [("", None), ("0", 0), ("2", 2)])
def test_the_setting_may_be_empty(monkeypatch: pytest.MonkeyPatch, value: str, expected: int | None) -> None:
    monkeypatch.setenv("OPENSEARCH_NUMBER_OF_REPLICAS", value)
    assert Settings().OPENSEARCH_NUMBER_OF_REPLICAS == expected


@pytest.mark.asyncio
async def test_new_indices_follow_the_number_of_nodes() -> None:
    indices = await _start(None)
    assert [b["settings"] for b in indices.created] == [{"number_of_shards": 1, **AUTO}] * 2


@pytest.mark.asyncio
async def test_a_number_is_used_as_it_is() -> None:
    explicit = {"auto_expand_replicas": "false", "number_of_replicas": 2}
    assert [b["settings"] for b in (await _start(2)).created] == [{"number_of_shards": 1, **explicit}] * 2
    assert (await _start(2, {"number_of_replicas": "1"})).updated == [explicit] * 2


@pytest.mark.asyncio
async def test_an_index_from_before_is_corrected_once() -> None:
    assert (await _start(None, {"number_of_replicas": "1"})).updated == [AUTO] * 2
    assert (await _start(None, {"number_of_replicas": "0", "auto_expand_replicas": "0-1"})).updated == []


@pytest.mark.asyncio
async def test_a_number_somebody_chose_is_left_alone() -> None:
    assert (await _start(None, {"number_of_replicas": "2"})).updated == []


@pytest.mark.asyncio
async def test_a_refusal_does_not_stop_the_service() -> None:
    assert (await _start(None, {"number_of_replicas": "1"}, refuses=True)).updated == []
