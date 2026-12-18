"""Store migration: jeedoo rows leave xjuggler's catalogue."""

import sqlite3

from custom_components.pornothek.store import SCHEMA, Store


def test_migration_moves_jeedoo_rows(tmp_path):
    db = sqlite3.connect(tmp_path / "pornothek.db")
    db.executescript(SCHEMA)
    db.execute("INSERT INTO titles (key, catalog, pid, name) VALUES ('xj-1', 'xj', 1, 'Shared')")
    db.execute("INSERT INTO titles (key, catalog, pid, name) VALUES ('xj-2', 'xj', 2, 'Wrong for jeedoo')")
    db.execute("INSERT INTO wishlist (site, account, shop, title_key) VALUES ('xjuggler', 'a', 'xjuggler', 'xj-1')")
    db.execute("INSERT INTO wishlist (site, account, shop, title_key) VALUES ('jeedoo', 'b', 'jeedoo', 'xj-1')")
    db.execute("INSERT INTO purchases (site, account, transaction_id, title_key, cancelled) VALUES ('jeedoo', 'b', 't1', 'xj-2', 0)")
    db.commit()
    db.close()
    (tmp_path / "covers" / "xj-2").mkdir(parents=True)
    (tmp_path / "covers" / "xj-2" / "0.jpg").write_bytes(b"x")

    store = Store(tmp_path)
    keys = {r[0] for r in store._db.execute("SELECT title_key FROM wishlist WHERE site='jeedoo'")}
    assert keys == {"jd-1"}
    assert store._db.execute("SELECT title_key FROM purchases").fetchone()[0] == "jd-2"
    titles = {r[0] for r in store._db.execute("SELECT key FROM titles")}
    assert titles == {"xj-1"}  # xj-2 was only used by jeedoo: gone, with its covers
    assert not (tmp_path / "covers" / "xj-2").exists()
    store.close()
    Store(tmp_path).close()  # second start: nothing left to migrate
