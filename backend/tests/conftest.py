"""A mode set in the environment that runs the tests never leaks into one (ADR-0032): tests choose their own."""

import os

import pytest

_MODE_VARIABLES = (
    "CEREBRO_ACCESS_MODE",
    "CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED",
    "CEREBRO_TOKEN",
    "CEREBRO_HOST",
    "CEREBRO_PORT",
    "CEREBRO_ORIGIN",
)


def pytest_configure(config: pytest.Config) -> None:
    for name in _MODE_VARIABLES:
        os.environ.pop(name, None)
