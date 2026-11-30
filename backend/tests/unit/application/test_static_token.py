"""The intranet edition's fixed credential and the client name it attributes (ADR I-0001)."""

import itertools

import pytest

from cerebro.application.errors import AuthenticationFailed
from cerebro.application.use_cases.authenticate_static_token import (
    AuthenticateStaticToken,
    InvalidStaticToken,
    StaticTokenRequest,
    client_name,
)
from cerebro.domain.access import AccessCeiling, Agent, Scope, validate_agent_name, validate_token_id
from cerebro.domain.enums import Sensitivity

TOKEN = "0123456789abcdef" * 4
RESTRICTED = AccessCeiling(Sensitivity.RESTRICTED)


@pytest.mark.parametrize(
    "token",
    [None, "", "a" * 31, "a" * 513, "a" * 31 + " ", "a" * 32 + "\n", "a" * 32 + "+", "a" * 32 + "=", "é" * 32],
)
def test_an_unusable_token_is_refused_without_being_repeated(token: str | None) -> None:
    with pytest.raises(InvalidStaticToken) as caught:
        AuthenticateStaticToken(token)
    if token:
        assert token not in str(caught.value)


@pytest.mark.parametrize("token", ["a" * 32, "a" * 512, "Az09_~-" * 5])
def test_the_length_bounds_are_inclusive(token: str) -> None:
    ctx = AuthenticateStaticToken(token).execute(StaticTokenRequest(token, RESTRICTED, None))
    assert ctx.ceiling == RESTRICTED


def test_the_token_grants_everything_to_the_named_client() -> None:
    ctx = AuthenticateStaticToken(TOKEN).execute(StaticTokenRequest(TOKEN, RESTRICTED, "Claude Code"))
    assert ctx.principal == Agent("claude-code")
    assert ctx.token_id == "claude-code"
    assert ctx.ceiling == RESTRICTED
    assert ctx.scopes == {Scope.READ, Scope.WRITE, Scope.CORE}
    assert not ctx.is_owner


def test_a_listener_still_lowers_the_ceiling() -> None:
    internal = AccessCeiling(Sensitivity.INTERNAL)
    assert AuthenticateStaticToken(TOKEN).execute(StaticTokenRequest(TOKEN, internal, None)).ceiling == internal


@pytest.mark.parametrize("secret", ["", TOKEN[:-1], TOKEN + "0", TOKEN.upper(), "x" * 10_000, "\ud800" * 40])
def test_any_other_secret_fails_alike(secret: str) -> None:
    with pytest.raises(AuthenticationFailed) as caught:
        AuthenticateStaticToken(TOKEN).execute(StaticTokenRequest(secret, RESTRICTED, "agent"))
    assert caught.value.__context__ is None


def test_neither_the_request_nor_the_use_case_shows_a_secret() -> None:
    assert TOKEN not in repr(StaticTokenRequest(TOKEN, RESTRICTED, None))
    assert TOKEN not in repr(vars(AuthenticateStaticToken(TOKEN)))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("claude-code", "claude-code"),
        ("Claude Code", "claude-code"),
        ("codex-mcp-client", "codex-mcp-client"),
        ("Visual Studio Code", "visual-studio-code"),
        ("Éditeur", "editeur"),
        ("@acme/agent", "acme-agent"),
        ("_probe", "probe"),
        ("__.-x_", "x_"),
        ("a\nWritten-by: owner", "a-written-by-owner"),
        ("x" * 200, "x" * 64),
        ("-" * 100 + "tail", "tail"),
        ("owner", "agent"),
        ("OWNER", "agent"),
        ("owner@host", "owner-host"),
        ("", "agent"),
        ("   ", "agent"),
        ("日本", "agent"),
        (None, "agent"),
        (7, "agent"),
        (["claude"], "agent"),
        ("\ud800", "agent"),
    ],
)
def test_client_names(raw: object, expected: str) -> None:
    assert client_name(raw) == expected


def test_every_normalized_name_is_a_valid_agent_name_and_credential_id() -> None:
    alphabet = ["a", "Z", "0", "_", "-", ".", "@", " ", "/", "é", "\n", "owner"]
    for parts in itertools.product(alphabet, repeat=3):
        for raw in ("".join(parts), "".join(parts) * 30):
            name = client_name(raw)
            assert validate_agent_name(name) == name
            assert validate_token_id(name) == name
