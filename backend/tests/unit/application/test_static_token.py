"""The intranet mode's fixed token (ADR-0032)."""

import pytest

from cerebro.application.use_cases.authenticate_static_token import InvalidStaticToken, check_static_token


@pytest.mark.parametrize(
    "token",
    [None, "", "a" * 31, "a" * 513, "a" * 31 + " ", "a" * 32 + "\n", "a" * 32 + "+", "a" * 32 + "=", "é" * 32],
)
def test_an_unusable_token_is_refused_without_being_repeated(token: str | None) -> None:
    with pytest.raises(InvalidStaticToken) as caught:
        check_static_token(token)
    if token:
        assert token not in str(caught.value)


@pytest.mark.parametrize("token", ["a" * 32, "a" * 512, "Az09_~-" * 5, "0123456789abcdef" * 4])
def test_the_length_bounds_are_inclusive(token: str) -> None:
    assert check_static_token(token) == token
