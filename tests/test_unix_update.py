"""update.sh, with played `docker`, `git` and `make` first on the PATH.

It adds to `make upgrade` what a server needs over the years: the new files, a
look at the disk before a full one stops Docker, and the removal of old images.
What `make upgrade` itself does is tested in test_upgrade_*.py.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="update.cmd is the one for Windows")

STAND_IN = """#!{python}
import json, os, pathlib, sys
home = pathlib.Path(__file__).resolve().parent; state = json.loads((home / "state.json").read_text())
tool = os.path.basename(sys.argv[0]); line = " ".join([tool, *sys.argv[1:]])
lake = os.environ.get("PRAHARI_LAKE_WRITER_ENABLED", "")
with open(home / "calls.log", "a") as log: log.write(line + (" lake=" + lake if tool == "make" else "") + "\\n")
if any(part in line for part in state["fail"]): print(state["says"], file=sys.stderr); sys.exit(1)
if "rev-parse" in line: print(state["head"])
if "git pull" in line and state["arrives"]:
    state.update(head="new", arrives=False); (home / "state.json").write_text(json.dumps(state))
if "docker info" in line: print(state["root"])
if " ps " in line: print("\\n".join(state["services"]))
if tool == "df": print("Filesystem 1024-blocks Used Available Capacity Mounted on\\n/dev/x 1 1 %d 1%% /" % (state["free_gb"] * 1048576))
"""


class Update:
    def __init__(self, tmp_path: Path) -> None:
        self.home, self.bin = tmp_path / "my prahari", tmp_path / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        shutil.copy(ROOT / "update.sh", self.home)
        for name, text in {"docker-compose.yml": "", "Makefile": "", ".env": "X=secret-value\n", "VERSION": "9.9.9\n"}.items():
            (self.home / name).write_text(text)
        (self.home / ".git").mkdir()
        for tool in ("docker", "git", "make", "df"):
            path = self.bin / tool
            path.write_text(STAND_IN.format(python=sys.executable))
            path.chmod(0o755)
        self.state: dict[str, object] = {
            "fail": [],
            "says": "played failure",
            "head": "old",
            "arrives": False,
            "root": str(tmp_path),
            "services": ["api"],
            "free_gb": 40,
        }

    def run(self, *args: str, env: dict[str, str] | None = None, **state: object) -> subprocess.CompletedProcess[str]:
        (self.bin / "state.json").write_text(json.dumps(self.state | state))
        (self.bin / "calls.log").write_text("")
        clean = {k: v for k, v in os.environ.items() if k not in ("MIN_FREE_GB", "PRAHARI_LAKE_WRITER_ENABLED")}
        clean["PATH"] = f"{self.bin}{os.pathsep}{clean['PATH']}"
        # Called from somewhere else, as a scheduled task would.
        return subprocess.run(
            ["bash", str(self.home / "update.sh"), *args], capture_output=True, text=True, env=clean | (env or {}), cwd="/", timeout=60
        )

    @property
    def calls(self) -> list[str]:
        return [c for c in (self.bin / "calls.log").read_text().splitlines() if not c.startswith("df ")]


@pytest.fixture
def update(tmp_path: Path) -> Update:
    return Update(tmp_path)


def test_it_fetches_upgrades_and_then_clears_old_images(update: Update) -> None:
    result = update.run()
    assert result.returncode == 0, result.stdout + result.stderr
    kept = [c for c in update.calls if c.startswith(("git pull", "make", "docker image"))]
    assert (
        kept[0] == "git pull --ff-only" and kept[1] == "make upgrade lake=" and kept[2].startswith("docker image prune -f --filter label=")
    )
    assert " -a" not in kept[2] and "volume" not in " ".join(update.calls)
    assert "Prahari 9.9.9 is running" in result.stdout and "secret-value" not in result.stdout + result.stderr


def test_the_full_setup_is_upgraded_whole(update: Update) -> None:
    assert update.run(services=["api", "ueba"]).returncode == 0
    assert "make upgrade PROFILE=full lake=true" in update.calls


@pytest.mark.parametrize(
    ("state", "says"),
    [
        ({"free_gb": 3}, "has 3 GB free"),
        ({"fail": ["docker info"]}, "Docker is not answering"),
        ({"fail": ["docker info"], "says": "permission denied while trying to connect"}, "may not use Docker"),
        ({"fail": ["git pull"]}, "could not be fetched"),
    ],
)
def test_it_stops_before_the_upgrade_when_something_is_wrong(update: Update, state: dict[str, Any], says: str) -> None:
    result = update.run(**state)
    assert result.returncode == 1 and says in result.stderr, result.stdout + result.stderr
    assert not [c for c in update.calls if c.startswith("make")]


def test_less_space_can_be_accepted(update: Update) -> None:
    assert update.run(free_gb=8, env={"MIN_FREE_GB": "8"}).returncode == 0
    assert update.run(env={"MIN_FREE_GB": "lots"}).returncode == 1


def test_without_settings_nothing_is_run(update: Update) -> None:
    (update.home / ".env").unlink()
    assert update.run().returncode == 1 and update.calls == []


def test_a_failed_upgrade_is_not_reported_as_done(update: Update) -> None:
    result = update.run(fail=["make upgrade"])
    assert result.returncode == 2 and "is running" not in result.stdout
    assert not [c for c in update.calls if "prune" in c]


def test_a_newer_script_takes_over(update: Update) -> None:
    result = update.run(arrives=True)
    assert result.returncode == 0 and result.stdout.count("Checking this computer") == 2
    assert update.calls.count("git pull --ff-only") == 1


def test_it_can_be_run_as_it_is() -> None:
    assert os.access(ROOT / "update.sh", os.X_OK)
