"""Writes the published SQLite file and its version.json, and reads them back."""
import hashlib
import json
import os
import sqlite3
from pathlib import Path

from mappings.model import COLUMNS, SCHEMA_VERSION, UNIQUE_KEYS, Row

# Same names, types and index names as the file Otaku already reads.
# Plain SQLite 3.x features only, because Kodi on Windows ships an old Python.
TABLES = (
    'CREATE TABLE anime (mal_id INTEGER PRIMARY KEY, mal_dub_id INTEGER,anilist_id INTEGER,'
    'kitsu_id INTEGER,anidb_id INTEGER,simkl_id INTEGER, thetvdb_id INTEGER, '
    'themoviedb_id INTEGER, imdb_id INTEGER, trakt_id INTEGER, mal_title TEXT, '
    'mal_picture TEXT, thetvdb_season INTEGER, thetvdb_part INTEGER, duration INTEGER, '
    'score REAL, status TEXT, anime_media_type TEXT, global_media_type TEXT, '
    'anime_media_episodes TEXT, global_media_episodes TEXT, UNIQUE(mal_id))',
    'CREATE TABLE activities (sync_id INTEGER PRIMARY KEY, last_updated TEXT NOT NULL)',
    'CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)',
)

INDEXES = (
    'CREATE UNIQUE INDEX ix_mal ON "anime" (mal_id ASC )',
    'CREATE UNIQUE INDEX ix_anilist ON "anime" (anilist_id ASC )',
    'CREATE UNIQUE INDEX ix_kitsu ON "anime" (kitsu_id ASC )',
    'CREATE UNIQUE INDEX ix_anidb ON "anime" (anidb_id ASC )',
    'CREATE UNIQUE INDEX ix_simkl ON "anime" (simkl_id ASC )',
    'CREATE INDEX ix_tvdb ON "anime" (thetvdb_id ASC )',
    'CREATE INDEX ix_tmdb ON "anime" (themoviedb_id ASC )',
    'CREATE INDEX ix_imdb ON "anime" (imdb_id ASC )',
    'CREATE INDEX ix_trakt ON "anime" (trakt_id ASC )',
)

# Only facts that never change between builds, or the bytes would differ daily.
META = (
    ('schema_version', str(SCHEMA_VERSION)),
    ('licence', 'Open Database License (ODbL) 1.0'),
    ('attribution', 'Built from open anime ID sources; see the project page for credits.'),
    ('homepage', 'https://github.com/avanbraeckel/otaku-mappings'),
)

INSERT_ANIME = 'INSERT INTO anime ({}) VALUES ({})'.format(
    ', '.join(COLUMNS), ', '.join('?' * len(COLUMNS)))


def content_hash(rows: dict[int, Row]) -> str:
    """sha256 over the schema and the stored values, so it survives header rewrites (WAL)."""
    digest = hashlib.sha256()
    digest.update(json.dumps([SCHEMA_VERSION, list(TABLES), list(INDEXES)]).encode('utf-8') + b'\n')
    # Round trip through SQLite so the hash sees values after type affinity, like a reader does.
    conn = sqlite3.connect(':memory:')
    try:
        conn.execute(TABLES[0])
        conn.executemany(INSERT_ANIME, _anime_tuples(rows))
        for row in conn.execute('SELECT * FROM anime ORDER BY mal_id'):
            digest.update(json.dumps(row, ensure_ascii=True).encode('utf-8') + b'\n')
    finally:
        conn.close()
    return digest.hexdigest()


def write_database(rows: dict[int, Row], path: Path) -> None:
    """Build the file next to `path`, then swap it in. The old file survives any failure."""
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    _remove(tmp)
    try:
        _build(rows, tmp, content_hash(rows))
        _fsync(tmp)
        os.replace(tmp, path)
    except BaseException:
        _remove(tmp)
        raise


def _build(rows: dict[int, Row], tmp: Path, content: str) -> None:
    conn = sqlite3.connect(str(tmp))
    try:
        conn.execute('PRAGMA journal_mode = DELETE')
        for statement in TABLES + INDEXES:
            conn.execute(statement)
        conn.executemany(INSERT_ANIME, _anime_tuples(rows))
        conn.execute("INSERT INTO activities (sync_id, last_updated) VALUES (1, '0')")
        conn.executemany('INSERT INTO meta (key, value) VALUES (?, ?)',
                         META + (('content_hash', content),))
        conn.execute('PRAGMA user_version = {}'.format(int(SCHEMA_VERSION)))
        conn.commit()
        conn.execute('VACUUM')
    finally:
        conn.close()


def _anime_tuples(rows: dict[int, Row]):
    for mal_id in sorted(rows):
        values = dict(rows[mal_id].values)
        values['mal_id'] = mal_id
        yield tuple(values.get(column) for column in COLUMNS)


def _fsync(path: Path) -> None:
    with open(path, 'rb') as handle:
        os.fsync(handle.fileno())


def _remove(path: Path) -> None:
    for leftover in (path, path.with_name(path.name + '-journal')):
        try:
            leftover.unlink()
        except FileNotFoundError:
            pass


def read_rows(path: Path) -> dict[int, dict]:
    """Every anime row as column -> value, keyed by MAL ID. Opens the file read-only."""
    uri = Path(path).resolve().as_uri() + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True)
    try:
        cursor = conn.execute('SELECT * FROM anime ORDER BY mal_id')
        names = [column[0] for column in cursor.description]
        return {row[0]: dict(zip(names, row)) for row in cursor}
    finally:
        conn.close()


def write_version(db_path: Path, version_path: Path, *, release: str, built_at: str,
                  sources: dict[str, str | None]) -> dict:
    """Write version.json for the file at `db_path` and return what was written."""
    data = Path(db_path).read_bytes()
    info = {
        'schema': _schema_of(db_path),
        'release': release,
        'content': read_content_hash(db_path),
        'sha256': hashlib.sha256(data).hexdigest(),
        'size': len(data),
        'rows': _count_rows(db_path),
        'built_at': built_at,
        'sources': {name: sources[name] for name in sorted(sources)},
    }
    Path(version_path).write_text(json.dumps(info, indent=2) + '\n', encoding='utf-8')
    return info


def read_content_hash(path: Path | None) -> str | None:
    """The fingerprint of the file's data, or None without a usable file."""
    try:
        return _query_one(path, "SELECT value FROM meta WHERE key = 'content_hash'") if path else None
    except (sqlite3.Error, TypeError):
        return None


def _schema_of(db_path: Path) -> int:
    return _query_one(db_path, 'PRAGMA user_version')


def _count_rows(db_path: Path) -> int:
    return _query_one(db_path, 'SELECT COUNT(*) FROM anime')


def _query_one(db_path: Path, sql: str):
    uri = Path(db_path).resolve().as_uri() + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()
