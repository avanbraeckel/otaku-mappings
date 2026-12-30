import json
import urllib.parse

import pytest

from mappings.sources import wikidata


def row(item, mal, **values):
    cells = {'i': {'type': 'uri', 'value': f'http://www.wikidata.org/entity/{item}'}, 'mal': {'type': 'literal', 'value': str(mal)}}
    cells.update({name: {'type': 'literal', 'value': str(value)} for name, value in values.items()})
    return cells


def make(*rows) -> bytes:
    return json.dumps({'head': {'vars': []}, 'results': {'bindings': list(rows)}}).encode()


def test_reads_every_id_kind():
    raw = make(row('Q1', 5, imdb='tt123', tvdb=7, tv=8, al=9, kitsu=10, anidb=11), row('Q2', 6, movie=12))
    data = wikidata.parse(raw)
    assert data.records[5].ids == {'imdb': 'tt123', 'tvdb': 7, 'tmdb_show': 8, 'anilist': 9, 'kitsu': 10, 'anidb': 11}
    assert data.records[6].ids == {'tmdb_movie': 12}
    assert data.as_of is None


def test_items_with_several_mal_ids_are_skipped():
    raw = make(row('Q1', 5, al=1), row('Q1', 6, al=1), row('Q2', 7, al=2))
    assert list(wikidata.parse(raw).records) == [7]


def test_several_values_for_one_key_drop_only_that_key():
    raw = make(row('Q1', 5, al=1, tvdb=3), row('Q1', 5, al=2, tvdb=3))
    assert wikidata.parse(raw).records[5].ids == {'tvdb': 3}


def test_repeated_identical_rows_are_fine():
    assert wikidata.parse(make(row('Q1', 5, al=1), row('Q1', 5, al=1))).records[5].ids == {'anilist': 1}


def test_bad_values_are_ignored():
    raw = make(row('Q1', 5, imdb='nm123', tvdb='abc', tv=-1, al=0), 'junk', {'i': 5}, row('Q2', 'x', al=1), row('Q3', 6))
    records = wikidata.parse(raw).records
    assert records[5].ids == {} and records[6].ids == {} and len(records) == 2


def test_wrong_shape_raises():
    for raw in (b'[]', b'{}', b'{"results": {}}', b'{"results": {"bindings": 3}}', b'<html>'):
        with pytest.raises(ValueError):
            wikidata.parse(raw)


def test_config_url_carries_the_query():
    from pathlib import Path
    config = json.loads((Path(__file__).resolve().parents[2] / 'config' / 'sources.json').read_text())['wikidata']
    query = urllib.parse.parse_qs(urllib.parse.urlparse(config['url']).query)['query'][0]
    assert query == wikidata.QUERY
    assert config['required'] is False and config['min_records'] == 6000
