from jsonschema import validate, ValidationError
import pytest

from app.classes.helpers.embed_helpers import (
    build_embed_meta,
    DEFAULT_TITLE,
    DEFAULT_DESCRIPTION,
    DEFAULT_IMAGE,
)
from app.classes.web.routes.api.crafty.config.index import embed_json_schema

BASE = "https://panel.example.com"


def _settings(**overrides):
    base = {
        "enabled": True,
        "title": "",
        "description": "",
        "image": "",
        "color": "#005cd1",
    }
    base.update(overrides)
    return base


def test_disabled_returns_none():
    assert build_embed_meta(_settings(enabled=False), BASE, "/login") is None


def test_defaults_when_blank():
    meta = build_embed_meta(_settings(), BASE, "/login")
    assert meta["title"] == DEFAULT_TITLE
    assert meta["description"] == DEFAULT_DESCRIPTION
    assert meta["image"] == f"{BASE}{DEFAULT_IMAGE}"
    assert meta["url"] == f"{BASE}/login"
    assert meta["color"] == "#005cd1"


def test_custom_values():
    meta = build_embed_meta(
        _settings(
            title="My Server",
            description="Come play!",
            image="banner.png",
            color="#abcdef",
        ),
        BASE,
        "/status",
    )
    assert meta["title"] == "My Server"
    assert meta["description"] == "Come play!"
    assert meta["image"] == f"{BASE}/static/assets/images/embed/banner.png"
    assert meta["url"] == f"{BASE}/status"
    assert meta["color"] == "#abcdef"


def test_embed_schema_accepts_partial():
    validate({"og_title": "Hi"}, embed_json_schema)  # should not raise


def test_embed_schema_rejects_unknown_property():
    with pytest.raises(ValidationError):
        validate({"bogus": "x"}, embed_json_schema)


def test_embed_schema_rejects_wrong_type():
    with pytest.raises(ValidationError):
        validate({"og_enabled": "yes"}, embed_json_schema)


def test_embed_schema_rejects_empty_object():
    with pytest.raises(ValidationError):
        validate({}, embed_json_schema)
