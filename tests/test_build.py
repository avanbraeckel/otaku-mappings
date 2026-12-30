"""End to end with tiny sources and no network."""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from mappings.build import Options, build
from mappings.output import read_rows

REPO_CONFIG = Path(__file__).parent.parent / 'config'
ANILIST = {1: 11, 2: 12, 3: 13}


def offline_database(shows):
    return json.dumps({'lastUpdate': '2026-12-29', 'data': [{
        'sources': [f'https://myanimelist.net/anime/{mal}', f'https://anilist.co/anime/{anilist}'],
        'title': f'Show {mal}', 'type': 'TV', 'episodes': 12, 'status': 'FINISHED',
        'animeSeason': {'season': 'FALL', 'year': 2020}, 'synonyms': [],
    } for mal, anilist in shows.items()]}).encode()


@pytest.fixture
def options(tmp_path):
    config = tmp_path / 'config'
    limits = json.loads((REPO_CONFIG / 'limits.json').read_text())
    limits.update(min_rows=2, min_golden_rows=1, min_fill=dict.fromkeys(limits['min_fill'], 0))
    config.mkdir()
    files = {
        'sources': {'offline_database': {'url': 'x', 'required': True, 'min_records': 2}},
        'overrides': {}, 'absolute_numbering': [], 'golden': {'1': {'title': 'Show 1', 'anilist_id': 11}},
        'limits': limits,
    }
    for name, content in files.items():
        (config / f'{name}.json').write_text(json.dumps(content))
    return Options(config=config, work=tmp_path / 'work', out=tmp_path / 'dist', previous=None,
                   release='2026-12-30', now=datetime(2026, 12, 30, tzinfo=timezone.utc), live_check=False)


def run(options, shows=ANILIST):
    return build(options, fetch=lambda url: offline_database(shows))


def again(options, tmp_path):
    previous = tmp_path / 'previous.db'
    (options.out / 'anime_mappings.db').replace(previous)
    options.previous = previous
    return options


def test_first_build_writes_everything(options):
    outcome = run(options)
    assert outcome.ok and outcome.changed, outcome.findings
    assert read_rows(options.out / 'anime_mappings.db')[1]['anilist_id'] == 11
    assert json.loads((options.out / 'version.json').read_text())['release'] == '2026-12-30'
    assert (options.out / 'report.md').read_text()


def test_same_data_is_not_a_change(options, tmp_path):
    run(options)
    outcome = run(again(options, tmp_path))
    assert outcome.ok and not outcome.changed


def test_swapped_ids_are_blocked(options):
    outcome = run(options, {1: 12, 2: 11, 3: 13})
    assert not outcome.ok and not outcome.changed


def test_unreachable_required_source_is_blocked(options):
    def offline(url):
        raise OSError('offline')
    outcome = build(options, fetch=offline)
    assert not outcome.ok
    assert (options.out / 'report.md').read_text()


def test_broken_download_uses_the_last_good_copy(options, tmp_path):
    run(options)
    outcome = build(again(options, tmp_path), fetch=lambda url: b'<html>')
    assert outcome.ok and not outcome.changed
