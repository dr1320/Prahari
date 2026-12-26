"""Alerts a source makes readable late, and the two places they used to vanish.

Both were found by attacking computers watched by Kavach EDR. A decoy file was
deleted ten seconds before Prahari's first poll. Kavach had raised the alert and
not indexed it yet, so the poll read nothing, kept no cursor, and the next one
looked back sixty seconds from the clock: the two critical alerts were never
asked for. The other needs two managers, whose alerts reach one index out of
order: the cursor moved past an alert nobody had read, and the overlap that then
re-read it threw it away.

The indexer here answers by time range and by when each row became searchable,
as the real one does. The connector and its cursor are the real ones; that the
scheduler stores a cursor from an empty poll is `test_scheduler.py`'s to check.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from app.connectors import wazuh
from app.connectors.wazuh import WazuhConnector

T0 = datetime(2026, 12, 26, 19, 58, 0, tzinfo=UTC)
AUTH: dict[str, Any] = {"indexer_url": "https://indexer.example:9200", "username": "prahari", "password": "secret"}


class Indexer:
    """Rows, each with its event time and the moment it became searchable."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, datetime, datetime]] = []
        self.now = T0

    def add(self, doc_id: str, at: int, searchable_at: int) -> None:
        self.rows.append((doc_id, T0 + timedelta(seconds=at), T0 + timedelta(seconds=searchable_at)))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        lookback = re.search(r"now-(\d+)s", json.dumps(body))
        assert lookback
        start = self.now - timedelta(seconds=int(lookback[1]))
        hits = [
            {
                "_id": doc_id,
                "_source": {
                    "@timestamp": event.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                    "rule": {"id": "100310", "level": 15, "description": doc_id},
                    "agent": {"name": "pc-1", "id": "002"},
                },
                "sort": [int(event.timestamp() * 1000), 1],
            }
            for doc_id, event, searchable in sorted(self.rows, key=lambda row: row[1])
            if searchable <= self.now and start <= event <= self.now
        ]
        return httpx.Response(200, json={"hits": {"hits": hits}})


@pytest.fixture
def indexer(monkeypatch: pytest.MonkeyPatch) -> Indexer:
    fake = Indexer()
    real = httpx.AsyncClient
    monkeypatch.setattr(wazuh.httpx, "AsyncClient", lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(fake)}))

    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return fake.now

    monkeypatch.setattr("app.connectors.base.datetime", Clock)
    return fake


async def _poll(indexer: Indexer, at: int, cursor: dict[str, Any] | None) -> tuple[list[str], dict[str, Any] | None]:
    indexer.now = T0 + timedelta(seconds=at)
    connector = WazuhConnector(**AUTH, vuln_mode="alerts")
    connector.set_checkpoint(cursor)
    rows = await connector.fetch_alerts(since_seconds=60)
    return [row["alert_id"] for row in rows], connector.get_checkpoint() or cursor


@pytest.mark.asyncio
async def test_an_alert_indexed_just_after_the_first_poll_is_read_by_the_next(indexer: Indexer) -> None:
    indexer.add("decoy", at=56, searchable_at=70)
    first, cursor = await _poll(indexer, 66, None)
    assert first == []
    assert (await _poll(indexer, 126, cursor))[0] == ["decoy"]


@pytest.mark.asyncio
async def test_a_quiet_source_keeps_the_window_open_until_something_arrives(indexer: Indexer) -> None:
    indexer.add("decoy", at=56, searchable_at=600)
    cursor = None
    for at in range(66, 600, 60):
        seen, cursor = await _poll(indexer, at, cursor)
        assert seen == []
    assert (await _poll(indexer, 666, cursor))[0] == ["decoy"]


@pytest.mark.asyncio
async def test_a_slower_managers_alert_is_kept_when_a_newer_one_was_read_first(indexer: Indexer) -> None:
    indexer.add("fast-manager", at=100, searchable_at=101)
    indexer.add("slow-manager", at=90, searchable_at=200)
    first, cursor = await _poll(indexer, 120, None)
    assert first == ["fast-manager"]
    second, cursor = await _poll(indexer, 210, cursor)
    assert second == ["slow-manager"], "older than the cursor and never read, so it must be raised"
    assert cursor and cursor["id"] == "fast-manager", "a late row alone must not move the cursor back"
    assert (await _poll(indexer, 270, cursor))[0] == [], "and neither row is raised twice"


@pytest.mark.asyncio
async def test_every_alert_is_raised_exactly_once_whatever_the_order(indexer: Indexer) -> None:
    for i in range(40):
        indexer.add(f"a{i:02}", at=i * 20, searchable_at=i * 20 + (i * 37) % 280)
    raised: list[str] = []
    cursor = None
    for at in range(30, 1300, 60):
        seen, cursor = await _poll(indexer, at, cursor)
        raised += seen
    assert sorted(raised) == [f"a{i:02}" for i in range(40)]


@pytest.mark.asyncio
async def test_a_cursor_stored_before_this_change_repeats_nothing(indexer: Indexer) -> None:
    indexer.add("old", at=80, searchable_at=80)
    indexer.add("cursor", at=90, searchable_at=90)
    stored = {"time": "2026-12-26T19:59:30.000Z", "id": "cursor"}
    assert (await _poll(indexer, 120, stored))[0] == []
