import json
import random
import sqlite3
from pathlib import Path

import pytest

from mappings import output
from mappings.model import COLUMNS, SCHEMA_VERSION, Row

EXPECTED_TYPES = [
    ('mal_id', 'INTEGER'), ('mal_dub_id', 'INTEGER'), ('anilist_id', 'INTEGER'),
    ('kitsu_id', 'INTEGER'), ('anidb_id', 'INTEGER'), ('simkl_id', 'INTEGER'),
    ('thetvdb_id', 'INTEGER'), ('themoviedb_id', 'INTEGER'), ('imdb_id', 'INTEGER'),
    ('trakt_id', 'INTEGER'), ('mal_title', 'TEXT'), ('mal_picture', 'TEXT'),
    ('thetvdb_season', 'INTEGER'), ('thetvdb_part', 'INTEGER'), ('duration', 'INTEGER'),
    ('score', 'REAL'), ('status', 'TEXT'), ('anime_media_type', 'TEXT'),
    ('global_media_type', 'TEXT'), ('anime_media_episodes', 'TEXT'),
    ('global_media_episodes', 'TEXT'),
]

LOOKUP_COLUMNS = ['mal_id', 'anilist_id', 'kitsu_id', 'anidb_id', 'simkl_id',
                  'thetvdb_id', 'themoviedb_id', 'imdb_id', 'trakt_id']


def make_row(mal_id, **overrides):
    values = {column: None for column in COLUMNS}
    values.update(mal_id=mal_id, anilist_id=mal_id + 1000, kitsu_id=mal_id + 2000,
                  anidb_id=mal_id + 3000, simkl_id=mal_id + 4000, thetvdb_id=mal_id + 5000,
                  themoviedb_id=mal_id + 6000, imdb_id='tt%07d' % mal_id, trakt_id=mal_id + 7000,
                  mal_title='Show %d' % mal_id)
    values.update(overrides)
    return Row(values=values)


def sample_rows(count=50):
    return {i: make_row(i) for i in range(1, count + 1)}


def test_schema_matches_expected(tmp_path):
    path = tmp_path / 'm.db'
    output.write_database(sample_rows(3), path)
    conn = sqlite3.connect(path)
    cols = [(r[1], r[2]) for r in conn.execute('PRAGMA table_info(anime)')]
    assert cols == EXPECTED_TYPES
    assert [r[0] for r in conn.execute('PRAGMA table_info(anime)')] == list(range(21))
    assert [c for c, _ in cols] == list(COLUMNS)
    act = [(r[1], r[2]) for r in conn.execute('PRAGMA table_info(activities)')]
    assert act == [('sync_id', 'INTEGER'), ('last_updated', 'TEXT')]
    assert list(conn.execute('SELECT * FROM activities')) == [(1, '0')]
    assert conn.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION
    assert conn.execute('PRAGMA journal_mode').fetchone()[0] == 'delete'
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    meta = dict(conn.execute('SELECT key, value FROM meta'))
    assert set(meta) == {'schema_version', 'licence', 'attribution', 'homepage', 'content_hash'}
    assert meta['content_hash'] == output.content_hash(sample_rows(3))
    assert meta['homepage'] == 'https://github.com/avanbraeckel/otaku-mappings'
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {'ix_mal', 'ix_anilist', 'ix_kitsu', 'ix_anidb', 'ix_simkl',
            'ix_tvdb', 'ix_tmdb', 'ix_imdb', 'ix_trakt'} <= names
    conn.close()


def test_round_trip_all_value_types(tmp_path):
    path = tmp_path / 'm.db'
    rows = {
        1: make_row(1, imdb_id='tt0123456', thetvdb_season='a', score=8.25,
                    thetvdb_id='movie', mal_title='Café アニメ'),
        2: make_row(2, imdb_id='tt9999999', thetvdb_season=3, thetvdb_part=2, score=None,
                    mal_dub_id=None, mal_picture='1015/138006.jpg'),
        3: make_row(3, anime_media_episodes='[1, 12]', duration=1440, score=7.0),
    }
    output.write_database(rows, path)
    back = output.read_rows(path)
    assert set(back) == {1, 2, 3}
    for mal_id, row in rows.items():
        for column in COLUMNS:
            expected = row.values[column]
            got = back[mal_id][column]
            assert got == expected and type(got) is type(expected), (mal_id, column)


def test_missing_columns_become_null(tmp_path):
    path = tmp_path / 'm.db'
    output.write_database({5: Row(values={'mal_title': 'x'})}, path)
    row = output.read_rows(path)[5]
    assert row['mal_id'] == 5 and row['mal_title'] == 'x' and row['anilist_id'] is None


def test_byte_identical(tmp_path):
    rows = sample_rows()
    a, b, c = (tmp_path / n for n in ('a.db', 'b.db', 'c.db'))
    output.write_database(rows, a)
    output.write_database(rows, b)
    items = list(rows.items())
    random.Random(1).shuffle(items)
    output.write_database(dict(items), c)
    assert a.read_bytes() == b.read_bytes() == c.read_bytes()


def test_overwrite_leaves_no_temp_files(tmp_path):
    path = tmp_path / 'm.db'
    output.write_database(sample_rows(2), path)
    output.write_database(sample_rows(4), path)
    assert len(output.read_rows(path)) == 4
    assert [p.name for p in tmp_path.iterdir()] == ['m.db']


@pytest.mark.parametrize('column', LOOKUP_COLUMNS)
def test_lookups_use_an_index(tmp_path, column):
    path = tmp_path / 'm.db'
    output.write_database(sample_rows(20), path)
    conn = sqlite3.connect(path)
    plan = ' '.join(str(r[3]) for r in conn.execute(
        'EXPLAIN QUERY PLAN SELECT mal_id FROM anime WHERE %s = ?' % column, (5,)))
    conn.close()
    assert 'SCAN' not in plan and ('INDEX' in plan or 'PRIMARY KEY' in plan), plan


def test_failure_keeps_old_file(tmp_path):
    path = tmp_path / 'm.db'
    output.write_database(sample_rows(3), path)
    before = path.read_bytes()
    bad = sample_rows(3)
    bad[2] = Row(values={'mal_title': object()})  # cannot be stored
    with pytest.raises(sqlite3.Error):
        output.write_database(bad, path)
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ['m.db']


@pytest.mark.parametrize('column', ['anilist_id', 'kitsu_id', 'anidb_id', 'simkl_id'])
def test_duplicate_unique_id_raises(tmp_path, column):
    path = tmp_path / 'm.db'
    rows = {1: make_row(1), 2: make_row(2, **{column: 1 + 1000 if column == 'anilist_id' else make_row(1).values[column]})}
    with pytest.raises(sqlite3.IntegrityError):
        output.write_database(rows, path)
    assert not path.exists()


def test_version_file(tmp_path):
    import hashlib
    db, version = tmp_path / 'm.db', tmp_path / 'version.json'
    output.write_database(sample_rows(7), db)
    info = output.write_version(db, version, release='2026-12-30', built_at='2026-12-30T04:00:00Z',
                                sources={'b': None, 'a': '2026-12-29'})
    text = version.read_text()
    assert text.endswith('\n') and json.loads(text) == info
    assert list(info) == ['schema', 'release', 'content', 'sha256', 'size', 'rows', 'built_at', 'sources']
    assert info['sha256'] == hashlib.sha256(db.read_bytes()).hexdigest()
    assert info['size'] == db.stat().st_size and info['rows'] == 7
    assert info['schema'] == SCHEMA_VERSION and info['release'] == '2026-12-30'
    assert list(info['sources']) == ['a', 'b']


def test_content_hash_reacts_to_values_not_order():
    rows = sample_rows(10)
    base = output.content_hash(rows)
    items = list(rows.items())
    random.Random(2).shuffle(items)
    assert output.content_hash(dict(items)) == base
    changed = sample_rows(10)
    changed[4].values['mal_title'] = 'Other'
    assert output.content_hash(changed) != base
    del changed[4]
    assert output.content_hash(changed) != base


def test_content_hash_uses_stored_values():
    a = {1: make_row(1, anime_media_episodes=12)}
    b = {1: make_row(1, anime_media_episodes='12')}
    assert output.content_hash(a) == output.content_hash(b)


def test_content_hash_reacts_to_index_change(monkeypatch):
    rows = sample_rows(3)
    base = output.content_hash(rows)
    monkeypatch.setattr(output, 'INDEXES', output.INDEXES[:-1])
    assert output.content_hash(rows) != base


def test_content_survives_wal_open(tmp_path):
    db, version = tmp_path / 'm.db', tmp_path / 'version.json'
    output.write_database(sample_rows(5), db)
    info = output.write_version(db, version, release='r', built_at='t', sources={})
    conn = sqlite3.connect(db)
    conn.execute('PRAGMA journal_mode = WAL')
    conn.execute('SELECT * FROM anime').fetchall()
    conn.close()
    import hashlib
    assert hashlib.sha256(db.read_bytes()).hexdigest() != info['sha256']
    conn = sqlite3.connect(db)
    stored = conn.execute("SELECT value FROM meta WHERE key = 'content_hash'").fetchone()[0]
    conn.close()
    assert stored == json.loads(version.read_text())['content']
