"""Gates that decide whether a freshly built mappings file may be published.

Every gate is one small function returning findings. A gate that crashes turns
into a blocking finding, so a broken check can never count as a pass.
"""
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from mappings.anilist import lookup_ids
from mappings.model import COLUMNS, MEDIA_TYPES, SCHEMA_VERSION, STATUSES, UNIQUE_KEYS, Finding
from mappings.output import read_rows

EXPECTED_TABLES = ('anime', 'activities', 'meta')
UNIQUE_COLUMNS = tuple(f'{key}_id' for key in UNIQUE_KEYS)
PLAIN_INDEX_COLUMNS = ('thetvdb_id', 'themoviedb_id', 'imdb_id', 'trakt_id')
ID_COLUMNS = (
    'mal_dub_id', 'anilist_id', 'kitsu_id', 'anidb_id', 'simkl_id',
    'thetvdb_id', 'themoviedb_id', 'imdb_id', 'trakt_id',
)
# Columns Otaku searches by.
LOOKUP_COLUMNS = ('mal_id',) + ID_COLUMNS[1:]
# Non-series rows keep a text label in thetvdb_id, older Otaku versions read it.
TVDB_LABELS = ('movie', 'ova', 'tv special', 'music video', 'web', 'other', 'hentai')
# Golden entries may carry these for humans; they are never compared.
GOLDEN_NOTES = ('title', 'group', 'note')
# Gate 2 findings that approve_changes may downgrade.
APPROVABLE = ('row_count', 'coverage', 'id_changes', 'previous')
# Columns whose values must not change much between releases, besides the IDs.
DETAIL_COLUMNS = ('thetvdb_season', 'anime_media_episodes', 'global_media_episodes', 'global_media_type')
RANGE_COLUMNS = ('anime_media_episodes', 'global_media_episodes')

IMDB = re.compile(r'tt\d+')
EPISODES = re.compile(r'(\d+) - (\d+)')
PICTURE = re.compile(r'[\w.\-]+(/[\w.\-]+)+')


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_id(value) -> bool:
    return _is_int(value) and value > 0


def _is_tvdb_id(value) -> bool:
    return _is_id(value) or (isinstance(value, str) and value.lower() in TVDB_LABELS)


def _is_imdb(value) -> bool:
    return isinstance(value, str) and IMDB.fullmatch(value) is not None


def _is_season(value) -> bool:
    return value == 'a' or (_is_int(value) and value >= 0)


def _is_episode_range(value) -> bool:
    match = isinstance(value, str) and EPISODES.fullmatch(value)
    return bool(match) and int(match[1]) <= int(match[2])


def _is_picture(value) -> bool:
    return isinstance(value, str) and PICTURE.fullmatch(value) is not None and '//' not in value


def _is_score(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 10


def _one_of(allowed):
    return lambda value: value in allowed


# column -> (what a valid value looks like, test). NULL is always allowed here.
VALUE_RULES = {
    'mal_dub_id': ('a positive integer', _is_id),
    'anilist_id': ('a positive integer', _is_id),
    'kitsu_id': ('a positive integer', _is_id),
    'anidb_id': ('a positive integer', _is_id),
    'simkl_id': ('a positive integer', _is_id),
    'thetvdb_id': ('a positive integer or a known label', _is_tvdb_id),
    'themoviedb_id': ('a positive integer', _is_id),
    'imdb_id': ("'tt' and digits", _is_imdb),
    'trakt_id': ('a positive integer', _is_id),
    'mal_picture': ('a path like 1015/138006.jpg', _is_picture),
    'thetvdb_season': ("a whole number or 'a'", _is_season),
    'thetvdb_part': ('a positive integer', _is_id),
    'duration': ('a positive integer', _is_id),
    'score': ('a number from 0 to 10', _is_score),
    'status': (f'one of {STATUSES}', _one_of(STATUSES)),
    'anime_media_type': (f'one of {MEDIA_TYPES}', _one_of(MEDIA_TYPES)),
    'global_media_type': ("'show' or 'movie'", _one_of(('show', 'movie'))),
    'anime_media_episodes': ("'N - M' with N <= M", _is_episode_range),
    'global_media_episodes': ("'N - M' with N <= M", _is_episode_range),
}


@dataclass
class Run:
    """Everything a gate may look at."""
    conn: sqlite3.Connection
    rows: dict[int, dict]
    previous: dict[int, dict] | None
    golden: dict
    limits: dict
    live_anilist: dict[int, set[int]] | None
    lookup: Callable[[list[int]], dict[int, set[int]] | None] = lookup_ids


def _examples(items, limit: int = 10) -> str:
    shown = ', '.join(str(item) for item in items[:limit])
    extra = len(items) - limit
    return f'{shown} (+{extra} more)' if extra > 0 else shown


def _blocking(check: str, message: str) -> Finding:
    return Finding(check, message, True)


def filled(rows: dict[int, dict], column: str) -> int:
    return sum(1 for row in rows.values() if row.get(column) is not None)


def _pct(part: int, whole: int) -> float:
    return 100 * part / whole if whole else 0.0


# Reading the file

def _open_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f'file:{quote(str(path))}?mode=ro', uri=True)


# Gate 1: the file itself

def check_structure(run: Run) -> list[Finding]:
    findings = _check_integrity(run.conn)
    findings += _check_tables(run.conn)
    findings += _check_columns(run.conn)
    findings += _check_indexes(run.conn)
    findings += _check_user_version(run.conn)
    return findings


def _check_integrity(conn) -> list[Finding]:
    result = [row[0] for row in conn.execute('PRAGMA integrity_check')]
    if result == ['ok']:
        return []
    return [_blocking('integrity', f'SQLite integrity_check failed: {_examples(result)}')]


def _table_names(conn) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _check_tables(conn) -> list[Finding]:
    present = _table_names(conn)
    missing = [name for name in EXPECTED_TABLES if name not in present]
    if 'anime' in missing:
        return [_blocking('anime_table', 'there is no anime table')]
    return [_blocking('tables', f'missing tables: {", ".join(missing)}')] if missing else []


def _check_columns(conn) -> list[Finding]:
    names = [row[1] for row in conn.execute('PRAGMA table_info(anime)')]
    missing = [name for name in COLUMNS if name not in names]
    extra = [name for name in names if name not in COLUMNS]
    findings = []
    if missing:
        findings.append(_blocking('columns', f'anime table lacks columns: {", ".join(missing)}'))
    elif tuple(n for n in names if n in COLUMNS) != COLUMNS:
        findings.append(_blocking('columns', f'anime columns are in the wrong order: {", ".join(names)}'))
    if extra:
        findings.append(Finding('columns', f'anime table has unexpected extra columns: {", ".join(extra)}'))
    return findings


def _indexed_columns(conn) -> dict[str, bool]:
    """First column of every index on anime -> whether any such index is unique."""
    indexed: dict[str, bool] = {}
    for _, name, unique, *_ in conn.execute('PRAGMA index_list(anime)'):
        info = conn.execute(f'PRAGMA index_info("{name}")').fetchall()
        if info:
            indexed[info[0][2]] = indexed.get(info[0][2], False) or bool(unique)
    return indexed


def _check_indexes(conn) -> list[Finding]:
    indexed = _indexed_columns(conn)
    missing = [c for c in UNIQUE_COLUMNS + PLAIN_INDEX_COLUMNS if c not in indexed]
    not_unique = [c for c in UNIQUE_COLUMNS if c in indexed and not indexed[c]]
    findings = []
    if missing:
        findings.append(_blocking('indexes', f'missing indexes on: {", ".join(missing)}'))
    if not_unique:
        findings.append(_blocking('indexes', f'indexes are not unique on: {", ".join(not_unique)}'))
    return findings


def _check_user_version(conn) -> list[Finding]:
    version = conn.execute('PRAGMA user_version').fetchone()[0]
    if version == SCHEMA_VERSION:
        return []
    return [_blocking('user_version', f'PRAGMA user_version is {version}, expected {SCHEMA_VERSION}')]


def check_values(run: Run) -> list[Finding]:
    bad: dict[str, list] = defaultdict(list)
    for mal_id, row in run.rows.items():
        if not _is_id(mal_id):
            bad['mal_id'].append(f'{mal_id!r}')
        for column, (_, is_valid) in VALUE_RULES.items():
            value = row.get(column)
            if value is not None and not is_valid(value):
                bad[column].append(f'MAL {mal_id}: {value!r}')
    return [
        _blocking('values', f'{column}: {len(items)} values are not {_what(column)}, e.g. {_examples(items)}')
        for column, items in bad.items()
    ]


def _what(column: str) -> str:
    return VALUE_RULES[column][0] if column in VALUE_RULES else 'a positive integer'


def check_unique(run: Run) -> list[Finding]:
    findings = []
    for column in UNIQUE_COLUMNS:
        owners: dict[object, list[int]] = defaultdict(list)
        for mal_id, row in run.rows.items():
            if row.get(column) is not None:
                owners[row[column]].append(mal_id)
        dupes = [f'{column} {value} on MAL {", ".join(map(str, ids))}' for value, ids in owners.items() if len(ids) > 1]
        if dupes:
            findings.append(_blocking('unique', f'{len(dupes)} duplicate {column} values, e.g. {_examples(dupes)}'))
    return findings


def check_titles(run: Run) -> list[Finding]:
    untitled = [m for m, row in run.rows.items() if not str(row.get('mal_title') or '').strip()]
    if not untitled:
        return []
    return [_blocking('titles', f'{len(untitled)} rows have no title, e.g. MAL {_examples(sorted(untitled))}')]


# Gate 2: against the previous release

def check_row_count(run: Run) -> list[Finding]:
    before, now = len(run.previous), len(run.rows)
    drop = _pct(before - now, before)
    if drop <= run.limits['max_row_drop_pct']:
        return []
    return [_blocking('row_count', f'rows fell from {before} to {now} ({drop:.1f}%, limit {run.limits["max_row_drop_pct"]}%)')]


def _optional(run: Run, column: str) -> bool:
    return column in run.limits.get('optional_columns', ())


def _loss(run: Run, check: str, message: str, column: str) -> Finding:
    """A required column blocks. An optional one only asks the owner to have a look."""
    optional = _optional(run, column)
    return Finding(check, message, blocking=not optional, attention=optional)


def check_coverage_change(run: Run) -> list[Finding]:
    findings = []
    for column in COLUMNS[1:]:
        before, now = filled(run.previous, column), filled(run.rows, column)
        if before < run.limits['min_filled_for_drop_check']:
            continue
        drop = _pct(before - now, before)
        if drop > run.limits['max_fill_drop_pct']:
            findings.append(_loss(
                run, 'coverage',
                f'{column}: filled values fell from {before} to {now} ({drop:.1f}%, limit {run.limits["max_fill_drop_pct"]}%)',
                column))
    return findings


def _range_changed(old, new) -> bool:
    """A range changed unless it is the same start with an end that only grew (airing shows)."""
    if old == new:
        return False
    before, after = EPISODES.fullmatch(str(old)), EPISODES.fullmatch(str(new))
    if before and after:
        return not (before[1] == after[1] and int(after[2]) >= int(before[2]))
    return True


def _differs(column: str, old, new) -> bool:
    return _range_changed(old, new) if column in RANGE_COLUMNS else old != new


def check_id_changes(run: Run) -> list[Finding]:
    findings = []
    limits = run.limits
    for column in ID_COLUMNS + DETAIL_COLUMNS:
        detail = column in DETAIL_COLUMNS
        limit = limits['max_changed_fields'] if detail else limits['max_changed_ids']
        changed, added = [], []
        for mal_id, old in run.previous.items():
            new = run.rows.get(mal_id)
            if new is None:
                continue
            if old.get(column) is None:
                if new.get(column) is not None:
                    added.append(f'MAL {mal_id}: {new[column]}')
            elif _differs(column, old[column], new.get(column)):
                changed.append(f'MAL {mal_id}: {old[column]} -> {new.get(column)}')
        if len(changed) > limit:
            findings.append(_loss(
                run, 'id_changes',
                f'{column}: {len(changed)} existing values changed or vanished (limit {limit}), e.g. {_examples(changed)}',
                column))
        if len(added) > limits['max_new_values']:
            findings.append(_loss(
                run, 'id_changes',
                f'{column}: {len(added)} new values on existing shows (limit {limits["max_new_values"]}), '
                f'e.g. {_examples(added)}',
                column))
    return findings


# Gate 3: absolute minimums

def check_minimums(run: Run) -> list[Finding]:
    findings = []
    if len(run.rows) < run.limits['min_rows']:
        findings.append(_blocking('minimums', f'only {len(run.rows)} rows, at least {run.limits["min_rows"]} expected'))
    for column, minimum in run.limits['min_fill'].items():
        share = filled(run.rows, column) / len(run.rows) if run.rows else 0.0
        if share < minimum:
            findings.append(_blocking('minimums', f'{column} is filled in {share:.1%} of rows, at least {minimum:.1%} expected'))
    return findings


# Gate 4: golden list

def check_golden(run: Run) -> list[Finding]:
    if len(run.golden) < run.limits['min_golden_rows']:
        return [_blocking('golden', f'golden list has {len(run.golden)} shows, at least {run.limits["min_golden_rows"]} expected')]
    unknown = sorted({c for pinned in run.golden.values() for c in pinned if c not in COLUMNS and c not in GOLDEN_NOTES})
    wrong = []
    for key, pinned in run.golden.items():
        wrong += _golden_mismatches(int(key), pinned, run.rows.get(int(key)))
    findings = []
    if unknown:
        findings.append(_blocking('golden', f'golden list has unknown fields: {", ".join(unknown)}'))
    if wrong:
        findings.append(_blocking('golden', f'{len(wrong)} golden values are wrong, e.g. {_examples(wrong)}'))
    return findings


def _golden_mismatches(mal_id: int, pinned: dict, row: dict | None) -> list[str]:
    name = f'MAL {mal_id} ({pinned.get("title", "?")})'
    if row is None:
        return [f'{name} is missing']
    return [
        f'{name} {column} is {row.get(column)!r}, expected {want!r}'
        for column, want in pinned.items()
        if column in COLUMNS and row.get(column) != want
    ]


# Gate 5: live AniList links

def _as_set(value) -> set:
    return set(value) if isinstance(value, (set, frozenset, list, tuple)) else {value}


def check_live_anilist(run: Run) -> list[Finding]:
    live = run.live_anilist
    if live is None:
        return [Finding('live_anilist', 'live AniList check did not run, so MAL to AniList links were not verified',
                        attention=True)]
    limits = run.limits
    compared = [(m, run.rows[m]['anilist_id'], _as_set(want)) for m, want in live.items()
                if m in run.rows and run.rows[m].get('anilist_id') is not None]
    if len(compared) < limits['live_min_comparisons']:
        return [_blocking('live_anilist', f'only {len(compared)} links could be compared with AniList, at least '
                                         f'{limits["live_min_comparisons"]} needed for a verdict')]
    wrong = _recheck([(m, got, want) for m, got, want in compared if got not in want], run.lookup)
    findings = []
    if wrong:
        share = _pct(len(wrong), len(compared))
        text = [f'MAL {m}: file has {got}, AniList has {", ".join(map(str, sorted(want)))}' for m, got, want in wrong]
        findings.append(Finding(
            'live_anilist', f'{len(wrong)} of {len(compared)} AniList links are wrong ({share:.2f}%, '
                            f'limit {limits["live_max_wrong_pct"]}%), e.g. {_examples(text)}',
            blocking=share > limits['live_max_wrong_pct']))
    findings += _live_missing(run, live)
    return findings


def _recheck(wrong: list, lookup) -> list:
    """Shows can have two AniList entries, so ask AniList for all of them before calling a link wrong."""
    if not wrong:
        return []
    try:
        every = lookup([m for m, _, _ in wrong]) or {}
    except Exception:
        every = {}
    return [(m, got, want | every.get(m, set())) for m, got, want in wrong if got not in every.get(m, set())]


def _live_missing(run: Run, live: dict) -> list[Finding]:
    known = [m for m in live if m in run.rows]
    missing = [m for m in known if run.rows[m].get('anilist_id') is None]
    if _pct(len(missing), len(known)) <= run.limits['live_max_missing_pct']:
        return []
    return [Finding('live_anilist', f'{len(missing)} of {len(known)} shows AniList knows have no AniList link, '
                                    f'e.g. MAL {_examples(sorted(missing))}')]


# Gate 6: Otaku's lookups

def check_lookups(run: Run) -> list[Finding]:
    failures = []
    for key, pinned in run.golden.items():
        mal_id = int(key)
        if mal_id not in run.rows:
            continue  # the golden gate reports missing shows
        for column in LOOKUP_COLUMNS:
            value = mal_id if column == 'mal_id' else pinned.get(column)
            if value is not None:
                failures += _lookup_problems(run, column, value, mal_id)
    if not failures:
        return []
    return [_blocking('lookups', f'{len(failures)} lookups returned the wrong rows, e.g. {_examples(failures)}')]


def _lookup_problems(run: Run, column: str, value, mal_id: int) -> list[str]:
    cursor = run.conn.execute(f'SELECT * FROM anime WHERE {column}=?', (value,))
    names = [d[0] for d in cursor.description]
    found = [dict(zip(names, row)) for row in cursor]
    ids = [row['mal_id'] for row in found]
    if mal_id not in ids:
        return [f'{column}={value!r} should find MAL {mal_id} but found {ids[:3]}']
    if column in UNIQUE_COLUMNS + ('mal_id',) and len(ids) > 1:
        return [f'{column}={value!r} found several rows: {ids[:3]}']
    return []


# Putting it together

STRUCTURE_STOPPERS = ('integrity', 'anime_table', 'structure')

ALWAYS_GATES = (
    ('values', check_values),
    ('unique', check_unique),
    ('titles', check_titles),
    ('minimums', check_minimums),
    ('golden', check_golden),
    ('live_anilist', check_live_anilist),
    ('lookups', check_lookups),
)
PREVIOUS_GATES = (
    ('row_count', check_row_count),
    ('coverage', check_coverage_change),
    ('id_changes', check_id_changes),
)


CRASHED = 'this check crashed'


def _guarded(name: str, gate, run: Run) -> list[Finding]:
    try:
        return gate(run)
    except Exception as exc:
        return [_blocking(name, f'{CRASHED} ({type(exc).__name__}: {exc}), treated as a failure')]


def _approve(findings: list[Finding]) -> list[Finding]:
    return [
        Finding(f.check, f'{f.message} [approved by hand]', False, f.attention) if f.blocking and f.check in APPROVABLE and CRASHED not in f.message else f
        for f in findings
    ]


def _previous_rows(previous_path: Path | None) -> tuple[dict[int, dict] | None, list[Finding]]:
    if previous_path is None:
        return None, []  # the first release has nothing to compare with
    try:
        return read_rows(Path(previous_path)), []
    except Exception as exc:
        note = f'previous release could not be read ({type(exc).__name__}: {exc}), so changes could not be compared'
        return None, [_blocking('previous', note)]


def run_checks(
    db_path: Path,
    previous_path: Path | None,
    golden: dict,
    limits: dict,
    live_anilist: dict[int, set[int]] | None,
    approve_changes: bool = False,
    lookup: Callable[[list[int]], dict[int, set[int]] | None] = lookup_ids,
) -> list[Finding]:
    db_path = Path(db_path)
    try:
        conn = _open_readonly(db_path)
    except Exception as exc:
        return [_blocking('structure', f'cannot open {db_path.name}: {exc}')]
    with closing(conn):
        return _run_gates(db_path, conn, previous_path, golden, limits, live_anilist, approve_changes, lookup)


def _run_gates(db_path, conn, previous_path, golden, limits, live_anilist, approve_changes, lookup) -> list[Finding]:
    run = Run(conn, {}, None, golden, limits, live_anilist, lookup)
    findings = _guarded('structure', check_structure, run)
    if any(f.blocking and f.check in STRUCTURE_STOPPERS for f in findings):
        return findings
    try:
        run.rows = read_rows(db_path)
    except Exception as exc:
        return findings + [_blocking('structure', f'cannot read the anime table: {exc}')]
    run.previous, previous_findings = _previous_rows(previous_path)
    findings += _approve(previous_findings) if approve_changes else previous_findings
    for name, gate in ALWAYS_GATES:
        findings += _guarded(name, gate, run)
    if run.previous is not None:
        changes = [f for name, gate in PREVIOUS_GATES for f in _guarded(name, gate, run)]
        findings += _approve(changes) if approve_changes else changes
    return findings
