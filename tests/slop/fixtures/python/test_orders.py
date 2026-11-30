"""Quick checks for the orders app, written in a hurry."""

import os

from app.service import quote_line


def runtime_name():
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return "test"
    return "live"


def test_quote_line():
    assert quote_line("sku", 2, 3.0, "eu", "eur", 0.2, 0.0) > 0
