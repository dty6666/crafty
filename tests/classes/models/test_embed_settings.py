from peewee import SqliteDatabase

from app.classes.models.management import CraftySettings, HelpersManagement


def _bind():
    db = SqliteDatabase(":memory:")
    return db


def test_new_row_has_embed_defaults():
    db = _bind()
    with db.bind_ctx([CraftySettings]):
        db.connect()
        db.create_tables([CraftySettings])
        CraftySettings.insert({CraftySettings.id: 1}).execute()
        row = CraftySettings.get_by_id(1)
        assert row.og_enabled is True
        assert row.og_title == ""
        assert row.og_description == ""
        assert row.og_image == ""
        assert row.og_color == "#005cd1"
        db.close()


def test_get_and_set_embed_settings():
    db = _bind()
    with db.bind_ctx([CraftySettings]):
        db.connect()
        db.create_tables([CraftySettings])
        CraftySettings.insert({CraftySettings.id: 1}).execute()

        settings = HelpersManagement.get_embed_settings()
        assert settings == {
            "enabled": True,
            "title": "",
            "description": "",
            "image": "",
            "color": "#005cd1",
        }

        HelpersManagement.set_embed_settings(
            {
                "og_enabled": False,
                "og_title": "My Server",
                "og_description": "Come play!",
                "og_image": "banner.png",
                "og_color": "#abcdef",
            }
        )
        updated = HelpersManagement.get_embed_settings()
        assert updated == {
            "enabled": False,
            "title": "My Server",
            "description": "Come play!",
            "image": "banner.png",
            "color": "#abcdef",
        }
        db.close()


def test_set_embed_settings_partial_update():
    db = _bind()
    with db.bind_ctx([CraftySettings]):
        db.connect()
        db.create_tables([CraftySettings])
        CraftySettings.insert({CraftySettings.id: 1}).execute()

        HelpersManagement.set_embed_settings({"og_title": "Only Title"})
        updated = HelpersManagement.get_embed_settings()
        assert updated["title"] == "Only Title"
        assert updated["color"] == "#005cd1"  # untouched
        db.close()
