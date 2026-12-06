import pytest

from recallfold import embed, store

pytestmark = pytest.mark.integration


def test_meaning_list_joins_when_the_service_answers(db, fake_embed):
    enc = embed.Encoder(fake_embed)
    a = store.remember(db, "rollback uses the blue green switch", encoder=enc)
    assert a["embedded"] is True
    store.remember(db, "unrelated gardening tips", encoder=enc)
    out = store.search(db, "blue green rollback", encoder=enc)
    assert out["meaning"] == "on" and out["items"][0]["id"] == a["id"]
    n = db.execute("SELECT count(*) AS n FROM embeddings").fetchone()["n"]
    db.rollback()
    assert n == 2
    assert store.embed_rows(db, enc) == 0   # nothing pending


def test_service_down_falls_back_to_full_text(db):
    down = embed.Encoder("http://127.0.0.1:9", timeout=1)
    a = store.remember(db, "rollback uses the blue green switch", encoder=down)
    assert a["embedded"] is False
    out = store.search(db, "rollback", encoder=down)
    assert out["meaning"] == "off" and [i["id"] for i in out["items"]] == [a["id"]]


def test_sync_catches_up_and_long_texts_get_chunks(db, fake_embed):
    store.remember(db, "line of a long note\n" * 120)
    enc = embed.Encoder(fake_embed)
    assert store.embed_rows(db, enc) == 1
    chunks = db.execute("SELECT count(*) AS n FROM embeddings").fetchone()["n"]
    db.rollback()
    assert chunks == 3
