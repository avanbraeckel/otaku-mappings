from mappings.model import Finding, SourceData
from mappings.report import build_report


def row(mal_id, **values):
    base = {'mal_id': mal_id, 'mal_title': f'Show {mal_id}', 'anilist_id': 1000 + mal_id, 'imdb_id': f'tt{mal_id}'}
    return {**base, **values}


PREVIOUS = {1: row(1), 2: row(2), 3: row(3), 4: row(4)}
ROWS = {1: row(1), 2: row(2, anilist_id=555), 3: row(3, imdb_id=None), 5: row(5), 6: row(6)}
SOURCES = [
    SourceData('animeapi', '2026-12-30', {}),
    SourceData('fribb', '2026-12-27', {}, from_cache=True),
    SourceData('anibridge', None, {}),
]
BLOCK = Finding('golden', '2 golden values are wrong, e.g. MAL 1 anilist_id is 5, expected 6', True)
WARN = Finding('golden_note', 'a small oddity')
ATTN = Finding('live_anilist', 'live AniList check did not run', attention=True)


def test_blocked_report_says_so_first():
    text = build_report([WARN, BLOCK], ROWS, PREVIOUS, SOURCES)
    assert text.startswith('# Build blocked: 5 shows, 1 blocking')
    assert 'Nothing was published' in text


def test_clean_report_starts_with_a_neutral_summary():
    text = build_report([], ROWS, PREVIOUS, SOURCES)
    assert text.startswith('# 5 shows, all checks passed\n')
    assert '## Warnings' not in text and '## Needs attention' not in text


def test_thousands_separator_in_summary():
    rows = {i: row(i) for i in range(1, 1235)}
    assert build_report([], rows, None, []).startswith('# 1,234 shows, all checks passed')


def test_warnings_and_attention_have_their_own_sections_after_the_facts():
    text = build_report([WARN, ATTN], ROWS, PREVIOUS, SOURCES)
    assert text.startswith('# 5 shows, all checks passed (1 warnings, 1 need attention)')
    assert text.index('## Coverage') < text.index('## Changes') < text.index('## Sources')
    assert text.index('## Sources') < text.index('## Needs attention') < text.index('## Warnings')
    assert '- **live_anilist**: live AniList check did not run' in text.split('## Needs attention')[1].split('## Warnings')[0]
    assert '- **golden_note**: a small oddity' in text.split('## Warnings')[1]


def test_blocking_section_comes_right_after_the_summary():
    text = build_report([BLOCK], ROWS, PREVIOUS, SOURCES)
    assert text.index('## Blocking') < text.index('## Coverage')
    assert '- **golden**: 2 golden values are wrong' in text


def test_coverage_shows_change_against_previous():
    text = build_report([], ROWS, PREVIOUS, SOURCES)
    assert '5 shows (+1 since the previous release)' in text
    assert '| anilist_id | 5 | 100.0% | +1 |' in text
    assert '| imdb_id | 4 | 80.0% | +0 |' in text


def test_coverage_without_previous_release():
    text = build_report([], ROWS, None, SOURCES)
    assert '| anilist_id | 5 | 100.0% | n/a |' in text
    assert 'No previous release to compare with.' in text


def test_sources_with_dates_and_cache_notes():
    text = build_report([], ROWS, PREVIOUS, SOURCES)
    assert '- animeapi: 2026-12-30' in text
    assert '- fribb: 2026-12-27 (download failed, last good copy used)' in text
    assert '- anibridge: date unknown' in text


def test_added_removed_and_changed_shows():
    text = build_report([], ROWS, PREVIOUS, SOURCES)
    assert 'Added: 2' in text and '- MAL 5: Show 5' in text
    assert 'Removed: 1' in text and '- MAL 4: Show 4' in text
    assert 'IDs changed or removed: 2' in text
    assert '- MAL 2: Show 2 (anilist_id 1002 -> 555)' in text
    assert '- MAL 3: Show 3 (imdb_id tt3 -> None)' in text


def test_examples_are_capped():
    previous = {i: row(i) for i in range(1, 31)}
    rows = {i: row(i, anilist_id=5000 + i) for i in range(1, 31)}
    text = build_report([], rows, previous, [])
    assert 'IDs changed or removed: 30' in text and '... and 25 more' in text
    assert '## Sources' not in text


def test_empty_build_does_not_crash():
    assert build_report([BLOCK], {}, None, []).startswith('# Build blocked: 0 shows')
