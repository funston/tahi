"""A missing embedding model must never be replaced silently."""
import pytest

from tahi.retrieval import ann


@pytest.fixture
def broken_model(monkeypatch):
    def fail(_name):
        raise OSError("model not found")

    monkeypatch.setattr(ann, "STEncoder", fail)
    monkeypatch.setattr(ann, "_ENCODER_CACHE", {})
    monkeypatch.delenv("TAHI_ENCODER_BACKEND", raising=False)
    monkeypatch.delenv("TAHI_STRICT", raising=False)


def test_fallback_warns(broken_model):
    with pytest.warns(RuntimeWarning, match="model not found"):
        assert isinstance(ann.get_encoder(), ann.HashedTokenEncoder)


def test_strict_mode_raises(broken_model, monkeypatch):
    monkeypatch.setenv("TAHI_STRICT", "1")
    with pytest.raises(RuntimeError, match="TAHI_STRICT"):
        ann.get_encoder()
