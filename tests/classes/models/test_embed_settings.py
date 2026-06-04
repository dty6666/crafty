from peewee import SqliteDatabase

from app.classes.models.management import CraftySettings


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
