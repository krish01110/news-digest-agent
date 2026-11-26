"""Every service is its own package called `app`, so tests load one service at a time."""
import importlib
import sys
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[2] / "services"


def load_service(name: str):
    """Import services/<name>/app/main.py fresh and return the module."""
    for mod in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[mod]
    path = str(SERVICES / name)
    sys.path.insert(0, path)
    try:
        return importlib.import_module("app.main")
    finally:
        sys.path.remove(path)


@pytest.fixture
def news():
    main = load_service("news-service")
    rss = sys.modules["app.rss"]
    rss._cache.clear()
    return main, rss


@pytest.fixture
def sentiment():
    return load_service("sentiment-service")


@pytest.fixture
def gateway():
    main = load_service("gateway")
    main._cache.clear()
    return main
