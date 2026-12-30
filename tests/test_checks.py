import json
import sqlite3
from pathlib import Path

import pytest

from mappings.checks import run_checks
from mappings.model import COLUMNS, SCHEMA_VERSION

ROOT = Path(__file__).resolve().parent.parent
ROWS = 20

LIMITS = {
    'min_rows': 10,
    'min_fill': {'anilist_id': 0.9, 'imdb_id': 0.5, 'status': 0.9},
    'max_row_drop_pct': 0.5,
    'max_fill_drop_pct': 1.0,
    'min_filled_for_drop_check': 5,
    'max_changed_ids': 2,
    'min_golden_rows': 3,
    'live_max_wrong_pct': 0.5,
    'live_min_comparisons': 10,
    'live_max_missing_pct': 5.0,
    'max_new_values': 3,
    'max_changed_fields': 2,
}

UNIQUE = ('anilist_id', 'kitsu_id', 'anidb_id', 'simkl_id')
PLAIN = ('thetvdb_id', 'themoviedb_id', 'imdb_id', 'trakt_id')


def make_row(i: int) -> dict:
    return {
        'mal_id': i, 'mal_dub_id': None, 'anilist_id': 1000 + i, 'kitsu_id': 2000 + i, 'anidb_id': 3000 + i,
        'simkl_id': 4000 + i, 'thetvdb_id': 5000 + i, 'themoviedb_id': 6000 + i, 'imdb_id': f'tt{7000 + i}',
        'trakt_id': 8000 + i, 'mal_title': f'Show {i}', 'mal_picture': f'{i}/{i * 10}.jpg', 'thetvdb_season': 1,
        'thetvdb_part': 1, 'duration': 1440, 'score': 7.5, 'status': 'FINISHED', 'anime_media_type': 'TV',
        'global_media_type': 'show', 'anime_media_episodes': '1 - 12', 'global_media_episodes': '1 - 12',
    }


def make_db(path: Path, rows=None, columns=COLUMNS, indexes=True, user_version=SCHEMA_VERSION) -> Path:
    rows = [make_row(i) for i in range(1, ROWS + 1)] if rows is None else rows
    conn = sqlite3.connect(path)
    conn.execute(f'CREATE TABLE anime ({", ".join(columns)})')
    conn.execute('CREATE TABLE activities (sync_id INTEGER PRIMARY KEY, last_updated TEXT NOT NULL)')
    conn.execute('CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)')
    if indexes:
        for column in UNIQUE:
            conn.execute(f'CREATE UNIQUE INDEX ix_{column} ON anime ({column})')
        for column in PLAIN:
            conn.execute(f'CREATE INDEX ix_{column} ON anime ({column})')
    for row in rows:
        names = [c for c in columns if c in row]
        conn.execute(f'INSERT INTO anime ({", ".join(names)}) VALUES ({", ".join("?" * len(names))})',
                     [row[c] for c in names])
    conn.execute(f'PRAGMA user_version = {user_version}')
    conn.commit()
    conn.close()
    return path


def edited_rows(**changes) -> list[dict]:
    """Rows where `changes` maps mal_id -> {column: value}."""
    rows = [make_row(i) for i in range(1, ROWS + 1)]
    for mal_id, values in changes.items():
        rows[int(mal_id.removeprefix('m')) - 1].update(values)
    return rows


GOLDEN = {
    '1': {'title': 'Show 1', 'anilist_id': 1001, 'imdb_id': 'tt7001'},
    '2': {'title': 'Show 2', 'anilist_id': 1002, 'thetvdb_season': 1, 'anime_media_episodes': '1 - 12'},
    '3': {'title': 'Show 3', 'kitsu_id': 2003, 'themoviedb_id': 6003},
}
LIVE = {i: {1000 + i} for i in range(1, ROWS + 1)}
NO_EXTRA = lambda ids: {}  # no network in tests


@pytest.fixture
def db(tmp_path):
    return make_db(tmp_path / 'new.db')


def check(db, previous=None, golden=GOLDEN, limits=LIMITS, live=LIVE, approve=False, lookup=NO_EXTRA):
    return run_checks(db, previous, golden, limits, live, approve, lookup)


def blocking(findings):
    return [f for f in findings if f.blocking]


def blocking_checks(findings) -> set[str]:
    return {f.check for f in blocking(findings)}


def test_valid_db_passes(db):
    assert check(db) == []


def test_valid_db_passes_against_identical_previous(db, tmp_path):
    previous = make_db(tmp_path / 'old.db')
    assert check(db, previous) == []


def test_missing_live_data_does_not_block_but_needs_attention(db):
    findings = check(db, live=None)
    assert blocking(findings) == []
    assert [(f.check, f.attention) for f in findings] == [('live_anilist', True)]


def test_truncated_file_blocks(db, tmp_path):
    data = db.read_bytes()
    broken = tmp_path / 'cut.db'
    broken.write_bytes(data[: len(data) // 2])
    assert blocking(check(broken))


def test_not_a_database_blocks(tmp_path):
    junk = tmp_path / 'junk.db'
    junk.write_bytes(b'this is not sqlite at all' * 100)
    assert blocking(check(junk))


def test_missing_file_blocks(tmp_path):
    assert blocking(check(tmp_path / 'nope.db'))


def test_missing_column_blocks(tmp_path):
    columns = [c for c in COLUMNS if c != 'score']
    broken = make_db(tmp_path / 'b.db', columns=columns)
    findings = check(broken)
    assert 'columns' in blocking_checks(findings)
    assert 'score' in next(f.message for f in findings if f.check == 'columns')


def test_missing_meta_table_blocks(tmp_path):
    path = make_db(tmp_path / 'b.db')
    conn = sqlite3.connect(path)
    conn.execute('DROP TABLE meta')
    conn.commit()
    conn.close()
    assert 'tables' in blocking_checks(check(path))


def test_wrong_user_version_blocks(tmp_path):
    assert 'user_version' in blocking_checks(check(make_db(tmp_path / 'b.db', user_version=0)))


def test_missing_index_blocks(tmp_path):
    findings = check(make_db(tmp_path / 'b.db', indexes=False))
    assert 'indexes' in blocking_checks(findings)
    assert 'trakt_id' in next(f.message for f in findings if f.check == 'indexes')


def test_duplicate_ids_block_even_without_index(tmp_path):
    rows = edited_rows(m2={'anilist_id': 1001})
    findings = check(make_db(tmp_path / 'b.db', rows, indexes=False))
    assert 'unique' in blocking_checks(findings)
    assert 'anilist_id 1001 on MAL 1, 2' in next(f.message for f in findings if f.check == 'unique')


def test_untitled_row_blocks(tmp_path):
    rows = edited_rows(m5={'mal_title': None}, m6={'mal_title': '  '})
    findings = check(make_db(tmp_path / 'b.db', rows))
    assert 'titles' in blocking_checks(findings)
    assert '2 rows have no title' in next(f.message for f in findings if f.check == 'titles')


@pytest.mark.parametrize('column, value', [
    ('anilist_id', '1005'),
    ('anilist_id', -5),
    ('anilist_id', 0),
    ('kitsu_id', 2.5),
    ('imdb_id', '7005'),
    ('imdb_id', ''),
    ('thetvdb_id', 'banana'),
    ('thetvdb_season', 'b'),
    ('thetvdb_season', -1),
    ('anime_media_episodes', '12 - 1'),
    ('anime_media_episodes', '1-12'),
    ('global_media_episodes', 'twelve'),
    ('status', 'DONE'),
    ('anime_media_type', 'tv'),
    ('global_media_type', 'series'),
    ('mal_picture', 'https://cdn.example.com/x.jpg'),
    ('mal_picture', ''),
    ('score', 11),
    ('duration', 'long'),
])
def test_garbage_values_block(tmp_path, column, value):
    rows = edited_rows(m7={column: value})
    findings = check(make_db(tmp_path / 'b.db', rows, indexes=False))
    assert 'values' in blocking_checks(findings)
    assert column in next(f.message for f in findings if f.check == 'values')


@pytest.mark.parametrize('column, value', [
    ('thetvdb_id', 'movie'),
    ('thetvdb_id', 'OVA'),
    ('thetvdb_season', 'a'),
    ('thetvdb_season', 0),
    ('mal_picture', 'encyc/A23413-3172137249.1614822413.jpg'),
    ('score', 8),
])
def test_odd_but_valid_values_pass(tmp_path, column, value):
    rows = edited_rows(m7={column: value})
    assert check(make_db(tmp_path / 'b.db', rows)) == []


def test_half_the_rows_gone_blocks(db, tmp_path):
    small = make_db(tmp_path / 'small.db', [make_row(i) for i in range(1, 11)])
    findings = check(small, db, golden=GOLDEN)
    assert {'row_count', 'coverage'} <= blocking_checks(findings)
    assert 'fell from 20 to 10' in next(f.message for f in findings if f.check == 'row_count')


def test_emptied_column_blocks(db, tmp_path):
    rows = [{**make_row(i), 'trakt_id': None} for i in range(1, ROWS + 1)]
    findings = check(make_db(tmp_path / 'b.db', rows), db)
    coverage = [f for f in findings if f.check == 'coverage']
    assert len(coverage) == 1 and coverage[0].blocking and 'trakt_id' in coverage[0].message
    assert 'id_changes' in blocking_checks(findings)


def test_emptied_column_blocks_without_previous_when_a_minimum_exists(tmp_path):
    rows = [{**make_row(i), 'imdb_id': None} for i in range(1, ROWS + 1)]
    findings = check(make_db(tmp_path / 'b.db', rows), golden={'1': {'anilist_id': 1001}, '2': {}, '3': {}})
    assert 'minimums' in blocking_checks(findings)


def swapped_rows(count: int) -> list[dict]:
    rows = [make_row(i) for i in range(1, ROWS + 1)]
    for i in range(0, count, 2):
        a, b = rows[i], rows[i + 1]
        a['anilist_id'], b['anilist_id'] = b['anilist_id'], a['anilist_id']
    return rows


def test_a_few_swapped_ids_pass_but_many_block(db, tmp_path):
    few = make_db(tmp_path / 'few.db', swapped_rows(2))
    assert 'id_changes' not in blocking_checks(check(few, db, golden={**GOLDEN, '1': {'title': 'x'}, '2': {}}, live=None))
    many = make_db(tmp_path / 'many.db', swapped_rows(8))
    findings = check(many, db, golden={'1': {}, '2': {}, '3': {}}, live=None)
    assert 'id_changes' in blocking_checks(findings)
    message = next(f.message for f in findings if f.check == 'id_changes')
    assert 'anilist_id: 8 existing values' in message and 'MAL 1: 1001 -> 1002' in message


def test_examples_are_capped_at_ten(db, tmp_path):
    rows = [{**make_row(i), 'mal_title': None} for i in range(1, ROWS + 1)]
    message = next(f.message for f in check(make_db(tmp_path / 'b.db', rows)) if f.check == 'titles')
    assert '(+10 more)' in message


def test_approve_changes_downgrades_only_change_findings(db, tmp_path):
    many = make_db(tmp_path / 'many.db', swapped_rows(8))
    golden = {'1': {}, '2': {}, '3': {}}
    findings = check(many, db, golden=golden, live=None, approve=True)
    approved = [f for f in findings if f.check == 'id_changes']
    assert approved and not approved[0].blocking and 'approved' in approved[0].message
    assert blocking(findings) == []


def test_approve_changes_does_not_hide_other_problems(db, tmp_path):
    rows = swapped_rows(8)
    rows[3]['status'] = 'DONE'
    broken = make_db(tmp_path / 'b.db', rows)
    findings = check(broken, db, golden={'1': {}, '2': {}, '3': {}}, live=None, approve=True)
    assert blocking_checks(findings) == {'values'}


def test_approve_changes_does_not_hide_a_shrunken_file(db, tmp_path):
    small = make_db(tmp_path / 'small.db', [make_row(i) for i in range(1, 6)])
    findings = check(small, db, approve=True)
    assert {'minimums', 'live_anilist'} <= blocking_checks(findings)


def test_no_previous_release_still_applies_minimums(tmp_path):
    findings = check(make_db(tmp_path / 'b.db', [make_row(i) for i in range(1, 5)]))
    assert 'minimums' in blocking_checks(findings)
    assert 'row_count' not in {f.check for f in findings}


def test_unreadable_previous_release_blocks_but_can_be_approved(db, tmp_path):
    junk = tmp_path / 'old.db'
    junk.write_bytes(b'x' * 500)
    assert blocking_checks(check(db, junk)) == {'previous'}
    assert blocking(check(db, junk, approve=True)) == []


def test_golden_mismatch_blocks(db):
    golden = {**GOLDEN, '1': {'title': 'Show 1', 'anilist_id': 999}}
    findings = check(db, golden=golden)
    assert blocking_checks(findings) >= {'golden', 'lookups'}
    assert 'anilist_id is 1001, expected 999' in next(f.message for f in findings if f.check == 'golden')


def test_golden_show_missing_from_file_blocks(db):
    golden = {**GOLDEN, '99': {'title': 'Ghost', 'anilist_id': 5}}
    message = next(f.message for f in check(db, golden=golden) if f.check == 'golden')
    assert 'MAL 99 (Ghost) is missing' in message


def test_golden_typo_in_field_blocks(db):
    golden = {**GOLDEN, '1': {'anilist': 1001}}
    assert 'golden' in blocking_checks(check(db, golden=golden))


def test_too_small_golden_list_blocks(db):
    assert 'golden' in blocking_checks(check(db, golden={'1': {'anilist_id': 1001}}))


def test_lookup_finds_wrong_row(tmp_path):
    rows = edited_rows(m2={'imdb_id': 'tt7001'})
    findings = check(make_db(tmp_path / 'b.db', rows))
    assert 'golden' not in blocking_checks(findings)
    assert findings == []  # imdb is not unique, MAL 1 is still among the results


def test_lookup_of_unique_column_must_return_one_row(tmp_path):
    rows = edited_rows(m2={'anilist_id': 1001})
    findings = check(make_db(tmp_path / 'b.db', rows, indexes=False))
    assert 'several rows' in next(f.message for f in findings if f.check == 'lookups')


def test_wrong_anilist_links_block(db, tmp_path):
    wrong = {m: ({1001 + m} if m <= 3 else a) for m, a in LIVE.items()}
    findings = check(db, live=wrong)
    assert 'live_anilist' in blocking_checks(findings)
    assert '3 of 20 AniList links are wrong' in next(f.message for f in findings if f.check == 'live_anilist')


def test_one_wrong_link_in_many_is_only_a_warning(tmp_path):
    rows = [make_row(i) for i in range(1, 401)]
    live = {i: {1000 + i} for i in range(1, 401)}
    live[7] = {5}
    limits = {**LIMITS, 'live_min_comparisons': 300}
    findings = check(make_db(tmp_path / 'big.db', rows), live=live, limits=limits)
    assert [(f.check, f.blocking) for f in findings] == [('live_anilist', False)]
    assert 'MAL 7' in findings[0].message


def test_too_few_live_comparisons_give_no_verdict(db):
    findings = check(db, live={1: {1001}, 2: {1002}})
    assert 'live_anilist' in blocking_checks(findings)
    assert 'needed for a verdict' in findings[0].message


def test_missing_anilist_links_warn(tmp_path):
    rows = [{**make_row(i), 'anilist_id': None} if i > 10 else make_row(i) for i in range(1, ROWS + 1)]
    findings = check(make_db(tmp_path / 'b.db', rows), limits={**LIMITS, 'min_fill': {}})
    warning = [f for f in findings if f.check == 'live_anilist']
    assert warning and not warning[0].blocking


def test_a_crashing_gate_blocks_instead_of_raising(db):
    findings = check(db, limits={k: v for k, v in LIMITS.items() if k != 'min_rows'})
    crashed = [f for f in findings if f.blocking and 'crashed' in f.message]
    assert crashed and crashed[0].check == 'minimums'


def test_a_crashing_change_gate_is_not_approvable(db, tmp_path):
    limits = {k: v for k, v in LIMITS.items() if k != 'max_changed_ids'}
    findings = check(db, make_db(tmp_path / 'old.db'), limits=limits, approve=True)
    assert 'id_changes' in blocking_checks(findings)


def test_real_limits_file_has_every_key_the_gates_use(db):
    limits = json.loads((ROOT / 'config' / 'limits.json').read_text())
    findings = check(db, limits=limits)
    assert not [f for f in findings if 'crashed' in f.message]


# The golden list

def load_golden() -> dict:
    return json.loads((ROOT / 'config' / 'golden.json').read_text())


def test_golden_file_shape():
    golden = load_golden()
    assert len(golden) >= 150
    for key, pinned in golden.items():
        assert key.isdigit() and pinned['title'] and pinned['group']
        assert pinned['anilist_id'] > 0
        assert set(pinned) <= set(COLUMNS) | {'title', 'group', 'note'}


def test_golden_collision_group_is_large_and_pins_only_anilist():
    collisions = [(k, v) for k, v in load_golden().items() if v['group'] == 'collision']
    assert len(collisions) >= 50
    assert all(int(k) >= 64000 and set(v) == {'title', 'group', 'anilist_id'} for k, v in collisions)


def test_golden_has_the_split_cour_example():
    pinned = load_golden()['40815']
    assert (pinned['thetvdb_season'], pinned['anime_media_episodes'], pinned['global_media_episodes']) == (1, '1 - 12', '15 - 26')


def test_golden_keeps_airing_absolute_shows_free_of_ranges():
    golden = load_golden()
    assert golden['21']['thetvdb_season'] == 'a'
    assert 'anime_media_episodes' not in golden['21']


def test_golden_ids_are_unique_where_the_file_must_be_unique():
    values = [(c, v[c]) for v in load_golden().values() for c in ('anilist_id', 'kitsu_id', 'anidb_id', 'simkl_id') if c in v]
    assert len(values) == len(set(values))


# Placeholder rows and collisions must be caught

def placeholder_rows(count: int) -> list[dict]:
    """Untitled rows with invented MAL IDs, the way an unfiltered import looks."""
    return [{**make_row(900_000 + i), 'mal_title': None, 'mal_picture': None} for i in range(count)]


def test_placeholder_rows_block(tmp_path):
    rows = [make_row(i) for i in range(1, ROWS + 1)] + placeholder_rows(5)
    findings = check(make_db(tmp_path / 'b.db', rows), live=LIVE)
    assert 'titles' in blocking_checks(findings)
    assert '5 rows have no title' in next(f.message for f in findings if f.check == 'titles')


def test_database_with_only_placeholders_is_blocked_everywhere(tmp_path):
    findings = check(make_db(tmp_path / 'b.db', placeholder_rows(ROWS)))
    assert {'titles', 'golden'} <= blocking_checks(findings)


def test_checking_does_not_modify_the_file(db):
    before = db.stat().st_mtime_ns
    check(db)
    assert db.stat().st_mtime_ns == before
    assert not Path(str(db) + '-journal').exists()


def test_losing_optional_ids_only_warns(tmp_path, db):
    without = make_db(tmp_path / 'without.db', [{**make_row(i), 'trakt_id': None} for i in range(1, ROWS + 1)])
    changes = {'coverage', 'id_changes'}
    assert changes <= blocking_checks(check(without, db))
    allowed = check(without, db, limits={**LIMITS, 'optional_columns': ['trakt_id']})
    assert not changes & blocking_checks(allowed)
    assert changes <= {finding.check for finding in allowed}
    assert all(f.attention for f in allowed if f.check in changes)


def test_dub_ids_are_optional_in_the_real_limits():
    limits = json.loads((ROOT / 'config' / 'limits.json').read_text())
    assert {'trakt_id', 'mal_dub_id'} <= set(limits['optional_columns'])


# Changes against the previous release

def fill_to_none(rows, column, upto):
    for row in rows[:upto]:
        row[column] = None
    return rows


def test_wrong_additions_on_existing_shows_block(db, tmp_path):
    old = make_db(tmp_path / 'old.db', fill_to_none([make_row(i) for i in range(1, ROWS + 1)], 'themoviedb_id', 10))
    findings = check(db, old)
    assert 'id_changes' in blocking_checks(findings)
    assert '10 new values on existing shows' in next(f.message for f in findings if f.check == 'id_changes')
    assert 'id_changes' not in blocking_checks(check(db, old, limits={**LIMITS, 'max_new_values': 10}))


def test_a_few_new_values_pass(db, tmp_path):
    old = make_db(tmp_path / 'old.db', fill_to_none([make_row(i) for i in range(1, ROWS + 1)], 'themoviedb_id', 3))
    assert 'id_changes' not in blocking_checks(check(db, old))


def shifted(column, count, by=100):
    rows = [make_row(i) for i in range(1, ROWS + 1)]
    for row in rows[:count]:
        row[column] = f'{1 + by} - {12 + by}'
    return rows


def test_shifted_episode_ranges_block(db, tmp_path):
    new = make_db(tmp_path / 'changed.db', shifted('global_media_episodes', 8))
    findings = check(new, db, golden={'1': {}, '2': {}, '3': {}})
    assert 'id_changes' in blocking_checks(findings)
    assert 'global_media_episodes: 8 existing values changed' in next(f.message for f in findings if f.check == 'id_changes')


def test_changed_seasons_and_media_types_block(db, tmp_path):
    for column, value in (('thetvdb_season', 2), ('global_media_type', 'movie')):
        rows = [{**make_row(i), column: value} for i in range(1, ROWS + 1)]
        findings = check(make_db(tmp_path / f'{column}.db', rows), db, golden={'1': {}, '2': {}, '3': {}})
        assert 'id_changes' in blocking_checks(findings), column


def test_a_range_whose_end_only_grew_is_not_a_change(db, tmp_path):
    rows = [{**make_row(i), 'anime_media_episodes': '1 - 13', 'global_media_episodes': '1 - 13'} for i in range(1, ROWS + 1)]
    new = make_db(tmp_path / 'changed.db', rows)
    assert 'id_changes' not in {f.check for f in check(new, db, golden={'1': {}, '2': {}, '3': {}})}


def test_a_range_whose_start_moved_is_a_change(db, tmp_path):
    rows = [{**make_row(i), 'anime_media_episodes': '2 - 13'} for i in range(1, ROWS + 1)]
    new = make_db(tmp_path / 'changed.db', rows)
    assert 'id_changes' in blocking_checks(check(new, db, golden={'1': {}, '2': {}, '3': {}}))


def test_losing_many_dub_ids_needs_attention_without_blocking(tmp_path):
    limits = {**LIMITS, 'optional_columns': ['mal_dub_id']}
    old = make_db(tmp_path / 'old.db', [{**make_row(i), 'mal_dub_id': 500 + i} for i in range(1, ROWS + 1)])
    new = make_db(tmp_path / 'new.db')
    findings = check(new, old, limits=limits)
    assert blocking(findings) == [] and findings and all(f.attention for f in findings)


# Live AniList links

def test_a_show_with_two_anilist_entries_is_not_wrong(db):
    live = {**LIVE, 5: {1005, 99}}
    assert check(db, live=live) == []


def test_links_missing_from_a_second_lookup_are_rechecked(db):
    live = {**LIVE, 1: {777}, 2: {778}}
    asked = []

    def lookup(ids):
        asked.append(sorted(ids))
        return {1: {1001, 777}, 2: {778}}

    findings = check(db, live=live, lookup=lookup)
    assert asked == [[1, 2]]
    assert '1 of 20 AniList links are wrong' in next(f.message for f in findings if f.check == 'live_anilist')


def test_a_failed_recheck_keeps_the_links_wrong(db):
    live = {**LIVE, 1: {777}}
    findings = check(db, live=live, lookup=lambda ids: None)
    assert '1 of 20' in next(f.message for f in findings if f.check == 'live_anilist')
