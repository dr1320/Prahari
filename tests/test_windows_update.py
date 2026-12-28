"""update.ps1, run by a real PowerShell against a played `docker` and `git`.

`docker compose pull` and `up -d` alone start new code on the old database.
Windows has no `make upgrade`, and nothing told its users about the step
between. The order of that step, and that nothing is touched when something is
wrong, is what these check. Both `docker` and `git` are PowerShell functions
that call the small program below, so the same tests run on Windows
PowerShell 5.1, where the quoting and error rules differ.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which(os.environ.get("PRAHARI_TEST_POWERSHELL", "pwsh"))
if SHELL is None and os.environ.get("PRAHARI_TEST_POWERSHELL"):
    raise RuntimeError("PRAHARI_TEST_POWERSHELL names a shell that is not here")
pytestmark = pytest.mark.skipif(SHELL is None, reason="needs PowerShell")

STAND_IN = r"""
import json, os, pathlib, sys
home = pathlib.Path(os.environ["STAND_IN"]); state = json.loads((home / "state.json").read_text())
tool, args = sys.argv[1], sys.argv[2:]
line = " ".join([tool, *args])
with open(home / "calls.log", "a") as log: log.write(line + "\n")
def save(): (home / "state.json").write_text(json.dumps(state))
if any(part in line for part in state["fail"]):
    print("played failure", file=sys.stderr); sys.exit(1)
if tool == "git":
    if "rev-parse" in args: print(state["head"])
    if "pull" in args and state["arrives"]: state["head"] = "new"; state["arrives"] = False; save()
elif "SELECT 1" in args: print("1")
elif "ls migrations" in line: print("\n".join(state["image"]))
elif "app.scripts.run_migrations" in args: state["applied"] = state["image"]; save()
elif "prahari_schema_migrations" in line: print("\n".join(state["applied"]))
elif " config " in line: print(json.dumps(state["config"]))
elif line.startswith("docker ps"): print("\n".join(state["docker_ps"]))
elif "{{.Name}}" in line: print("\n".join(state["names"]))
elif args[-1:] == ["{{.Service}}"]: print("\n".join(state["full"]))
elif " cp " in line: pathlib.Path(args[-1]).write_bytes(b"x" * state["dump_bytes"])
elif " ps " in line: print("\n".join(state["services"]))
elif "info" in args: print("noise on stderr", file=sys.stderr)
"""


class Update:
    def __init__(self, tmp_path: Path) -> None:
        self.home = tmp_path / "Prahari new"  # a space, as in C:\Users\First Last
        self.home.mkdir()
        shutil.copy(ROOT / "update.ps1", self.home)
        (self.home / "docker-compose.yml").write_text("services: {}\n")
        (self.home / ".env").write_text("PRAHARI_CREDENTIAL_KEY=k3y-value\nPRAHARI_CONSOLE_URL=http://localhost:3100\n")
        (self.home / "VERSION").write_text("9.9.9\n")
        (self.home / ".git").mkdir()
        sql = self.home / "services" / "api" / "migrations"
        sql.mkdir(parents=True)
        for name in ("001_a.sql", "002_b.sql"):
            (sql / name).write_text("SELECT 1;\n")
        (self.home / "stand_in.py").write_text(STAND_IN)
        self.state = {
            "fail": [],
            "head": "old",
            "arrives": False,
            "image": ["001_a.sql", "002_b.sql"],
            "applied": ["001_a.sql"],
            "dump_bytes": 10,
            "config": {"services": {"api": {}}},
            "docker_ps": [],
            "names": ["prahari-ollama"],
            "full": [],
            "services": ["api|running|healthy|0", "ollama-pull|exited||0", "litellm|exited||1"],
        }

    def run(self, *args: str, **state: object) -> subprocess.CompletedProcess[str]:
        self.state.update(state)
        (self.home / "state.json").write_text(json.dumps(self.state))
        (self.home / "calls.log").write_text("")
        call = f"& '{sys.executable}' '{self.home / 'stand_in.py'}'"
        script = (
            f"function docker {{ {call} docker @args }}; function git {{ {call} git @args }}; function Start-Sleep {{ }}; "
            f"& '{self.home / 'update.ps1'}' {' '.join(args or ('-MinFreeGB', '1'))}; exit $LASTEXITCODE"
        )
        env = os.environ | {"STAND_IN": str(self.home), "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1"}
        env.pop("PRAHARI_PULL_POLICY", None)
        assert SHELL
        command = [SHELL, "-NoProfile", *(["-ExecutionPolicy", "Bypass"] if os.name == "nt" else []), "-Command", script]
        return subprocess.run(command, capture_output=True, text=True, env=env, timeout=120)

    @property
    def calls(self) -> list[str]:
        return (self.home / "calls.log").read_text().splitlines()

    def at(self, part: str) -> int:
        found = [n for n, line in enumerate(self.calls) if part in line]
        assert found, f"{part!r} was never run: {self.calls}"
        return found[0]

    def ran(self, part: str) -> bool:
        return any(part in line for line in self.calls)


@pytest.fixture
def update(tmp_path: Path) -> Update:
    return Update(tmp_path)


def test_the_steps_run_in_the_order_that_keeps_the_data_safe(update: Update) -> None:
    result = update.run()
    assert result.returncode == 0, result.stdout + result.stderr
    order = [
        "docker info",
        "git pull",
        "compose pull",
        "ls migrations",
        "pg_dump",
        "pg_restore",
        " cp ",
        "app.scripts.run_migrations",
        "compose up -d",
    ]
    places = [update.at(step) for step in order[:-1]]
    assert places == sorted(places), update.calls
    start = [n for n, line in enumerate(update.calls) if line == "docker compose up -d"]
    assert start and start[0] > places[-1], "nothing new starts on the old database"
    assert "PRAHARI_MIGRATIONS_STRICT=1" in update.calls[update.at("app.scripts.run_migrations")]
    assert len(list((update.home / "backups").glob("before-9.9.9-*.dump"))) == 1
    assert "http://localhost:3100" in result.stdout and "k3y-value" not in result.stdout + result.stderr
    prune = update.calls[update.at("image prune")]
    assert "label=" in prune and " -a" not in prune and "volume" not in " ".join(update.calls)


@pytest.mark.parametrize(
    ("state", "says"),
    [
        ({"fail": ["docker info"]}, "Docker is not answering"),
        ({"fail": ["git pull"]}, "could not be fetched"),
        ({"fail": ["compose pull"]}, "download did not finish"),
        ({"image": ["001_a.sql"]}, "different versions"),
        ({"fail": ["pg_dump"]}, "backup failed"),
        ({"fail": ["pg_restore"]}, "backup failed"),
        ({"dump_bytes": 0}, "backup failed"),
    ],
)
def test_nothing_is_changed_when_something_is_wrong_first(update: Update, state: dict[str, object], says: str) -> None:
    result = update.run(**state)
    assert result.returncode == 1 and says in result.stdout, result.stdout + result.stderr
    assert not update.ran("app.scripts.run_migrations") and "docker compose up -d" not in update.calls
    assert not list(update.home.glob("backups/*.dump"))


def test_a_full_disk_stops_it_before_the_download(update: Update) -> None:
    result = update.run("-MinFreeGB", "1000")
    if "1000 GB" not in result.stdout:
        pytest.skip("this disk really has a terabyte free")
    assert result.returncode == 1 and not update.ran("compose pull") and not update.ran("git")


@pytest.mark.parametrize("env", [None, "PRAHARI_CREDENTIAL_KEY=\n"])
def test_missing_settings_stop_it(update: Update, env: str | None) -> None:
    (update.home / ".env").unlink()
    if env:
        (update.home / ".env").write_text(env)
    assert update.run().returncode == 1
    assert update.calls == []


def test_a_failed_database_upgrade_starts_nothing_and_names_the_backup(update: Update) -> None:
    result = update.run(fail=["app.scripts.run_migrations"])
    assert result.returncode == 2 and "backups" in result.stdout
    assert "docker compose up -d" not in update.calls
    assert len(list((update.home / "backups").glob("*.dump"))) == 1


def test_a_part_that_keeps_failing_is_named(update: Update) -> None:
    result = update.run(services=["api|running|healthy|0", "fusion|restarting||1"])
    assert result.returncode == 3 and "not running: fusion" in result.stdout


def test_a_newer_script_takes_over(update: Update) -> None:
    result = update.run(arrives=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("Checking this computer") == 2 and sum(c == "git pull --ff-only" for c in update.calls) == 1


def test_moved_ports_stay_moved(update: Update) -> None:
    (update.home / "docker-compose.ports.yml").write_text("services: {}\n")
    assert update.run().returncode == 0
    assert all("docker-compose.ports.yml" in c for c in update.calls if c.startswith("docker compose"))


@pytest.fixture
def taken() -> Iterator[int]:
    """A port that this test itself holds, as the Ollama app holds 11434."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        yield held.getsockname()[1]


def _config(port: int, address: str = "127.0.0.1") -> dict[str, object]:
    ports = [{"target": 11434, "published": str(port), "host_ip": address}]
    return {"services": {"api": {}, "ollama": {"ports": ports}}}


def test_a_port_another_program_holds_is_named_before_anything_changes(update: Update, taken: int) -> None:
    result = update.run(config=_config(taken))
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"Port {taken}, which Prahari needs for ollama, is used by" in result.stdout and "-MovePorts" in result.stdout
    assert not update.ran("git pull") and not update.ran("compose pull")


def test_another_projects_container_is_named(update: Update, taken: int) -> None:
    result = update.run(config=_config(taken), docker_ps=[f"their-ollama|127.0.0.1:{taken}->11434/tcp"])
    assert result.returncode == 1 and "is used by their-ollama" in result.stdout


def test_praharis_own_running_parts_are_not_in_its_way(update: Update, taken: int) -> None:
    result = update.run(config=_config(taken), docker_ps=[f"prahari-ollama|127.0.0.1:{taken}->11434/tcp"])
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_full_setup_is_updated_whole(update: Update) -> None:
    result = update.run(full=["api", "ueba"])
    assert result.returncode == 0, result.stdout + result.stderr
    for step in ("pull", "up -d"):
        assert f"docker compose --profile full {step}" in update.calls


def test_the_script_is_readable_to_windows_powershell() -> None:
    assert (ROOT / "update.ps1").read_bytes().startswith(b"\xef\xbb\xbf"), "5.1 reads a file without a BOM as ANSI"
