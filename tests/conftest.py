import pytest

from src import config


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    """Point storage at a throwaway data directory for the duration of a test."""
    root = tmp_path / "data"
    root.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", root)
    return root
