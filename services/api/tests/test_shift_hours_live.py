"""A shift that covers no time is refused, when it is made and when it is changed.

Changing one checked only the time zone, so a shift could be left with no days
and would never hand over. Real sign-in and database, through the shipped app.
"""

from __future__ import annotations

from typing import Any

import pytest
from accounts_world import ADMIN_SIGNIN, World

pytest_plugins = ("accounts_world",)
pytestmark = pytest.mark.asyncio

URL = "/api/v1/operating-model/shifts"
NIGHT: dict[str, Any] = {"name": "Night", "timezone": "Asia/Kolkata", "start_minute": 1320, "end_minute": 360, "weekdays": [1, 2]}


@pytest.mark.parametrize(
    ("change", "says"),
    [({"end_minute": 1320}, "same time"), ({"weekdays": []}, "at least one"), ({"weekdays": [9]}, "at least one")],
)
async def test_a_shift_that_never_runs_is_refused(world: World, change: dict[str, Any], says: str) -> None:
    headers = await world.as_(world.admin, ADMIN_SIGNIN)
    made = await world.client.post(URL, json=NIGHT, headers=headers)
    assert made.status_code == 201, made.text

    for answer in (
        await world.client.post(URL, json=NIGHT | {"name": "Other"} | change, headers=headers),
        await world.client.patch(f"{URL}/{made.json()['id']}", json=NIGHT | change, headers=headers),
    ):
        assert answer.status_code == 422 and says in answer.json()["detail"], answer.text
    kept = (await world.client.get(URL, headers=headers)).json()
    assert [(s["end_minute"], s["weekdays"]) for s in kept] == [(360, [1, 2])]
