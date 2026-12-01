"""``CEREBRO_ACCESS_MODE``: the startup checks of the intranet mode and the commands it refuses (ADR-0032)."""

import contextlib
import os
import socket
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cerebro.application.dto import IssueAgentTokenRequest, RevokeAgentTokenRequest
from cerebro.application.use_cases.authenticate_static_token import StaticTokenRequest
from cerebro.bootstrap.access_mode import AccessMode, read_access_mode
from cerebro.bootstrap.browser import owner_credentials
from cerebro.bootstrap.container import build_container
from cerebro.bootstrap.intranet_config import check_intranet
from cerebro.bootstrap.settings import ConfigurationError, load_settings
from cerebro.domain.access import AccessCeiling, AccessContext, Scope
from cerebro.domain.enums import Sensitivity
from tests.integration.content_kit import SampleRepo, make_sample_repo
from tests.integration.test_cli_bootstrap import SAMPLE

TOKEN = "fixture-token-" + "0123456789abcdef" * 3
UNAVAILABLE = "MCP server unavailable"
"""What a start that passed every check reports when it cannot listen."""
MARKER = "cerebro-intranet"
OWNER = AccessContext.for_owner(AccessCeiling(Sensitivity.RESTRICTED))


def binary(name: str) -> str:
    return str(Path(sys.executable).with_name(name))


@dataclass
class Instance:
    root: Path
    sample: SampleRepo
    config: Path

    @property
    def state(self) -> Path:
        return self.sample.state_dir

    @property
    def marker(self) -> Path:
        return self.sample.root / ".git" / MARKER


def make_instance(tmp_path: Path, *, marked: bool = True) -> Instance:
    sample = make_sample_repo(tmp_path)
    config = tmp_path / "instance.toml"
    config.write_text(SAMPLE.replace("keys/fernet.key", "secrets/cerebro.key"))
    instance = Instance(tmp_path, sample, config)
    if marked:
        instance.marker.write_text("intranet\n")
    return instance


def environment(**changes: str | None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("CEREBRO_")}
    env.update(
        CEREBRO_ACCESS_MODE="intranet",
        CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED="yes",
        CEREBRO_TOKEN=TOKEN,
    )
    for name, value in changes.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return env


def snapshot(root: Path) -> dict[str, tuple[int, int, int]]:
    found = {}
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        found[str(path.relative_to(root))] = (info.st_mode, info.st_size, info.st_mtime_ns)
    return found


def start(
    instance: Instance, *arguments: str, command: str = "cerebro-mcp", env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """A start that must end by itself, having created and changed nothing and repeated no secret."""
    before = snapshot(instance.root)
    done = subprocess.run(
        [binary(command), "--config", str(instance.config), *arguments],
        env=environment() if env is None else env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert snapshot(instance.root) == before
    assert TOKEN not in done.stdout + done.stderr
    return done


def refused(done: subprocess.CompletedProcess[str], *named: str) -> None:
    assert done.returncode == 2, done.stderr
    assert UNAVAILABLE not in done.stderr
    for text in named:
        assert text in done.stderr, done.stderr


def start_on_a_taken_port(instance: Instance) -> subprocess.CompletedProcess[str]:
    """A start that gets as far as listening, and no further."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        probe.listen()
        return start(instance, env=environment(CEREBRO_PORT=str(probe.getsockname()[1])))


def test_a_valid_configuration_passes_every_check_and_only_then_listens(tmp_path: Path) -> None:
    instance = make_instance(tmp_path)
    done = start_on_a_taken_port(instance)
    assert done.returncode == 1
    assert UNAVAILABLE in done.stderr
    assert not instance.state.exists()


def test_standard_content_without_the_mark_never_starts_even_with_empty_state(tmp_path: Path) -> None:
    instance = make_instance(tmp_path, marked=False)
    elsewhere = tmp_path / "fresh-state"
    for env in (environment(), environment(CEREBRO_STATE_DIR=str(elsewhere))):
        done = start(instance, env=env)
        refused(done, MARKER, "conversion")
        assert "state directory" not in done.stderr
    assert not elsewhere.exists()
    assert not instance.state.exists()


@pytest.mark.parametrize("kind", ["directory", "link", "dangling", "git-link", "no-repository"])
def test_the_mark_must_be_a_regular_file_in_the_repository(tmp_path: Path, kind: str) -> None:
    instance = make_instance(tmp_path, marked=False)
    env = environment()
    if kind == "directory":
        instance.marker.mkdir()
    elif kind in ("link", "dangling"):
        target = tmp_path / "target"
        if kind == "link":
            target.touch()
        instance.marker.symlink_to(target)
    elif kind == "git-link":
        git = instance.sample.root / ".git"
        (git / MARKER).touch()
        git.rename(tmp_path / "moved.git")
        git.symlink_to(tmp_path / "moved.git", target_is_directory=True)
    else:
        env = environment(CEREBRO_CONTENT_DIR=str(tmp_path / "absent"))
    refused(start(instance, env=env), MARKER)


def test_an_owner_password_stops_the_start(tmp_path: Path) -> None:
    instance = make_instance(tmp_path)
    owner_credentials(instance.sample.settings).provision(b"synthetic")
    refused(start(instance), "owner.verifier", "conversion")


def test_anything_in_the_verifiers_place_stops_the_start(tmp_path: Path) -> None:
    instance = make_instance(tmp_path)
    instance.state.mkdir(mode=0o700)
    (instance.state / "owner.verifier").symlink_to(tmp_path / "absent")
    refused(start(instance), "owner.verifier")


@contextlib.contextmanager
def tokens(instance: Instance) -> Iterator[str]:
    """A standard instance's state with one issued token."""
    container = build_container(instance.sample.settings)
    issued = container.use_cases.issue_agent_token.execute(
        IssueAgentTokenRequest(
            agent="fixture",
            scopes=frozenset({Scope.READ}),
            ceiling=AccessCeiling(Sensitivity.INTERNAL),
            expires_at=datetime.now(UTC) + timedelta(seconds=1),
        ),
        OWNER,
    )
    yield issued.token_id


@pytest.mark.parametrize("state", ["active", "revoked", "expired"])
def test_any_token_record_stops_the_start(tmp_path: Path, state: str) -> None:
    instance = make_instance(tmp_path)
    with tokens(instance) as token_id:
        if state == "revoked":
            build_container(instance.sample.settings).use_cases.revoke_agent_token.execute(
                RevokeAgentTokenRequest(token_id=token_id), OWNER
            )
        if state == "expired":
            with contextlib.closing(sqlite3.connect(instance.state / "state.sqlite")) as db, db:
                db.execute("UPDATE tokens SET expires_at = '2000-01-01T00:00:00+00:00'")
    refused(start(instance), "token", "state.sqlite", "conversion")


def test_a_token_record_only_in_the_journal_is_found(tmp_path: Path) -> None:
    instance = make_instance(tmp_path)
    build_container(instance.sample.settings)  # a clean state database
    database = instance.state / "state.sqlite"
    # A process that ends without closing leaves its row in the write-ahead log alone.
    code = (
        "import os, sqlite3, sys; db = sqlite3.connect(sys.argv[1], isolation_level=None); "
        "db.execute('PRAGMA wal_autocheckpoint=0'); "
        "db.execute(\"INSERT INTO tokens VALUES ('t','h','a','public','read','x','x',NULL,NULL)\"); os._exit(0)"
    )
    subprocess.run([sys.executable, "-c", code, str(database)], check=True, timeout=30)
    assert (instance.state / "state.sqlite-wal").stat().st_size > 0
    refused(start(instance), "token")


def test_an_empty_state_database_of_this_version_is_accepted_and_left_alone(tmp_path: Path) -> None:
    instance = make_instance(tmp_path)
    build_container(instance.sample.settings)
    # Cleanly closed, the database has no journal files, and the check must not create them.
    for suffix in ("-wal", "-shm"):
        (instance.state / f"state.sqlite{suffix}").unlink(missing_ok=True)
    done = start_on_a_taken_port(instance)
    assert UNAVAILABLE in done.stderr, done.stderr


@pytest.mark.parametrize("damage", ["garbage", "empty", "unknown-version", "no-table", "link", "directory", "closed"])
def test_a_state_database_that_cannot_be_judged_stops_the_start(tmp_path: Path, damage: str) -> None:
    instance = make_instance(tmp_path)
    instance.state.mkdir(mode=0o700)
    database = instance.state / "state.sqlite"
    if damage == "garbage":
        database.write_bytes(b"not a database" * 100)
    elif damage == "empty":
        database.touch()
    elif damage in ("unknown-version", "no-table"):
        with contextlib.closing(sqlite3.connect(database)) as db, db:
            db.execute(f"PRAGMA user_version = {99 if damage == 'unknown-version' else 5}")
            db.execute("CREATE TABLE other (x)")
    elif damage == "link":
        database.symlink_to(tmp_path / "absent")
    elif damage == "directory":
        database.mkdir()
    else:
        database.touch(mode=0)
        if os.access(database, os.R_OK):
            pytest.skip("this user reads files without permission")
    refused(start(instance), "state.sqlite")


@pytest.mark.parametrize("changed", ["state.sqlite", "state.sqlite-wal"])
def test_a_state_database_that_changes_during_the_check_stops_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    from cerebro.adapters.outbound.sqlite import standard_credentials

    instance = make_instance(tmp_path)
    build_container(instance.sample.settings)
    copy = standard_credentials._copy

    def interfere(source: Path, destination: Path, *, optional: bool = False) -> None:
        copy(source, destination, optional=optional)
        if source.name.endswith("-wal"):
            with (instance.state / changed).open("ab") as stream:
                stream.write(b"x")

    monkeypatch.setattr(standard_credentials, "_copy", interfere)
    with pytest.raises(ConfigurationError, match="changed while being read"):
        check_intranet(["--config", str(instance.config)], environment())


def test_an_unusable_temporary_directory_is_named_as_such(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    instance = make_instance(tmp_path)
    build_container(instance.sample.settings)

    def unusable(**options: str) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("cerebro.adapters.outbound.sqlite.standard_credentials.TemporaryDirectory", unusable)
    with pytest.raises(ConfigurationError, match="temporary directory"):
        check_intranet(["--config", str(instance.config)], environment())


def test_check_config_says_what_it_leaves_unchecked(tmp_path: Path) -> None:
    instance = make_instance(tmp_path, marked=False)
    done = subprocess.run(
        [binary("cerebro"), "--config", str(instance.config), "--check-config"],
        env=environment(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0
    assert "intranet checks" in done.stderr


def test_a_linked_mark_is_reported_by_init_content_too(tmp_path: Path) -> None:
    instance = make_instance(tmp_path, marked=False)
    (tmp_path / "target").touch()
    instance.marker.symlink_to(tmp_path / "target")
    # ``init-content`` verifies existing content, which has to be private.
    instance.sample.root.chmod(0o700)
    done = subprocess.run(
        [binary("cerebro"), "--config", str(instance.config), "init-content"],
        env=environment(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert MARKER in done.stderr, (done.returncode, done.stderr)


@pytest.mark.parametrize(
    ("changes", "named"),
    [
        ({"CEREBRO_TOKEN": None}, "CEREBRO_TOKEN"),
        ({"CEREBRO_TOKEN": "short-secret-value"}, "CEREBRO_TOKEN"),
        ({"CEREBRO_TOKEN": "a" * 40 + "="}, "CEREBRO_TOKEN"),
        ({"CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED": None}, "CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED"),
        ({"CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED": ""}, "CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED"),
        ({"CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED": "YES"}, "CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED"),
        ({"CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED": "true"}, "CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED"),
        ({"CEREBRO_PRIVATE_PORT": "8765"}, "CEREBRO_PRIVATE_PORT"),
        ({"CEREBRO_PRIVATE_PORT": ""}, "CEREBRO_PRIVATE_PORT"),
        ({"CEREBRO_HOST": "localhost"}, "CEREBRO_HOST"),
        ({"CEREBRO_HOST": "fe80::1%eth0"}, "CEREBRO_HOST"),
        ({"CEREBRO_PORT": "0"}, "CEREBRO_PORT"),
        ({"CEREBRO_PORT": "70000"}, "CEREBRO_PORT"),
        ({"CEREBRO_ORIGIN": "ftp://localhost"}, "CEREBRO_ORIGIN"),
        ({"CEREBRO_ORIGIN": "http://localhost/"}, "CEREBRO_ORIGIN"),
        ({"CEREBRO_CONTENT_DIR": ""}, "CEREBRO_CONTENT_DIR"),
    ],
)
def test_an_incoherent_variable_stops_the_start(tmp_path: Path, changes: dict[str, str | None], named: str) -> None:
    done = start(make_instance(tmp_path), env=environment(**changes))
    refused(done, named)
    assert "short-secret-value" not in done.stderr


@pytest.mark.parametrize(
    "arguments",
    [
        ("--host", "127.0.0.1"),
        ("--private-port", "8765"),
        ("--private-origin", "https://localhost:8765"),
        ("--enable-public",),
        ("--public-port", "8766"),
        ("--public-origin=https://localhost:8766",),
        ("--public-ceiling", "internal"),
        ("--public-browser-ceiling", "internal"),
    ],
)
def test_every_standard_option_is_refused_even_at_its_default(tmp_path: Path, arguments: tuple[str, ...]) -> None:
    done = start(make_instance(tmp_path), *arguments)
    refused(done, arguments[0].partition("=")[0], "standard access mode")


def test_all_standard_options_given_are_named(tmp_path: Path) -> None:
    done = start(make_instance(tmp_path), "--enable-public", "--public-port", "9000")
    refused(done, "--enable-public", "--public-port")


@pytest.mark.parametrize("arguments", [("--public",), ("--token", TOKEN), ("--public-port",)])
def test_other_arguments_are_refused_without_being_repeated(tmp_path: Path, arguments: tuple[str, ...]) -> None:
    refused(start(make_instance(tmp_path), *arguments), "invalid arguments")


def test_the_container_option_excludes_a_host_and_needs_docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    instance = make_instance(tmp_path)
    env = environment()
    base = ["--config", str(instance.config), "--container"]
    marker = tmp_path / "dockerenv"
    monkeypatch.setattr("cerebro.bootstrap.intranet_config._DOCKER_MARKER", marker)
    with pytest.raises(ConfigurationError, match="Docker"):
        check_intranet(base, dict(env))
    marker.touch()
    checked = check_intranet(base, dict(env))
    assert (checked.host, checked.port) == ("0.0.0.0", 8770)
    with pytest.raises(ConfigurationError, match="CEREBRO_HOST"):
        check_intranet(base, {**env, "CEREBRO_HOST": "127.0.0.1"})


def test_the_checked_configuration(tmp_path: Path) -> None:
    checked_ceiling = AccessCeiling(Sensitivity.RESTRICTED)
    instance = make_instance(tmp_path)
    arguments = ["--config", str(instance.config), "--web-dist", str(tmp_path)]
    env = environment()
    checked = check_intranet(arguments, env)
    assert (checked.host, checked.port, checked.origin) == ("127.0.0.1", 8770, "http://localhost:8770")
    assert checked.web_dist == tmp_path
    assert checked.settings == load_settings(instance.config, {})
    assert checked.authenticate.execute(StaticTokenRequest(TOKEN, checked_ceiling, None)).scopes == set(Scope)
    assert TOKEN not in repr(checked)
    assert "CEREBRO_TOKEN" not in env
    given = environment(CEREBRO_HOST="::", CEREBRO_PORT="443", CEREBRO_ORIGIN="https://cerebro.example.invalid")
    checked = check_intranet(arguments, given)
    assert (checked.host, checked.port, checked.origin) == ("::", 443, "https://cerebro.example.invalid")
    assert check_intranet(arguments, environment(CEREBRO_PORT="80")).origin == "http://localhost"


def test_the_token_leaves_the_environment_even_when_the_start_is_refused() -> None:
    env = environment(CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED=None)
    with pytest.raises(ConfigurationError):
        check_intranet([], env)
    assert "CEREBRO_TOKEN" not in env


def test_the_mode_values() -> None:
    assert read_access_mode({}) is AccessMode.STANDARD
    assert read_access_mode({"CEREBRO_ACCESS_MODE": "standard"}) is AccessMode.STANDARD
    assert read_access_mode({"CEREBRO_ACCESS_MODE": "intranet"}) is AccessMode.INTRANET


@pytest.mark.parametrize("value", ["", " ", "Intranet", "STANDARD", "intranet ", "open"])
@pytest.mark.parametrize(
    ("command", "arguments"),
    [("cerebro-mcp", ()), ("cerebro-mcp-stdio", ()), ("cerebro", ("health",)), ("cerebro", ("token", "list"))],
)
def test_any_other_mode_value_stops_every_command(
    tmp_path: Path, value: str, command: str, arguments: tuple[str, ...]
) -> None:
    instance = make_instance(tmp_path)
    before = snapshot(tmp_path)
    prefix = [] if command == "cerebro-mcp-stdio" else ["--config", str(instance.config)]
    done = subprocess.run(
        [binary(command), *prefix, *arguments],
        env=environment(CEREBRO_ACCESS_MODE=value),
        input="",
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 2
    assert "CEREBRO_ACCESS_MODE" in done.stderr
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize(
    "arguments", [("token", "list"), ("token", "issue", "agent"), ("token", "revoke", "id"), ("owner-password",)]
)
def test_token_and_password_commands_explain_their_refusal(tmp_path: Path, arguments: tuple[str, ...]) -> None:
    done = start(make_instance(tmp_path), *arguments, command="cerebro")
    refused(done, arguments[0], "intranet access mode", "CEREBRO_TOKEN")
    assert done.stdout == ""


def test_the_stdio_bridge_explains_its_refusal() -> None:
    done = subprocess.run(
        [binary("cerebro-mcp-stdio")],
        env=environment(CEREBRO_MCP_TOKEN="a" * 40),
        input="",
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 2
    assert "intranet access mode" in done.stderr
    assert "/mcp" in done.stderr


def test_init_content_marks_only_a_repository_it_creates_in_intranet_mode(tmp_path: Path) -> None:
    config = tmp_path / "settings.toml"
    config.write_text(SAMPLE)

    def init(mode: str) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(
            [binary("cerebro"), "--config", str(config), "init-content"],
            env=environment(CEREBRO_ACCESS_MODE=mode),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert done.returncode == 0, done.stderr
        return done

    marker = tmp_path / "content" / ".git" / MARKER
    assert init("intranet").stderr == ""
    assert marker.is_file()
    assert not marker.is_symlink()
    assert marker.stat().st_mode & 0o777 == 0o600
    status = subprocess.run(
        ["git", "-C", str(tmp_path / "content"), "status", "--porcelain"], capture_output=True, check=True
    )
    assert status.stdout == b""
    marker.unlink()
    for mode in ("intranet", "standard"):
        done = init(mode)
        assert not marker.exists()
        # Only an intranet operator is told that the existing repository was left as it was.
        assert (MARKER in done.stderr) == (mode == "intranet")


def test_the_standard_mode_ignores_the_intranet_variables(tmp_path: Path) -> None:
    instance = make_instance(tmp_path, marked=False)
    env = environment(CEREBRO_ACCESS_MODE="standard", CEREBRO_TOKEN="short", CEREBRO_PORT="x", CEREBRO_ORIGIN="x")
    listed = subprocess.run(
        [binary("cerebro"), "--config", str(instance.config), "token", "list"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (listed.returncode, listed.stdout.strip()) == (0, "[]"), listed.stderr
