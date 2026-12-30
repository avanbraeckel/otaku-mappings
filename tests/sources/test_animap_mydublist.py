import json

import pytest

from mappings.sources import animap, mydublist


def animap_raw(entries, anime=(), version=2, generated_at='2026-12-28T09:55:05Z') -> bytes:
    return json.dumps({'version': version, 'generated_at': generated_at, 'anime': list(anime), 'entries': entries}).encode()


ANIME = [{'anidb_id': 23, 'tvdb_id': 100}, {'anidb_id': 24, 'tvdb_id': 100}, {'anidb_id': 25, 'tvdb_id': 200},
         {'anidb_id': 26}]


def test_reads_ids_and_tvdb_through_the_anidb_row():
    raw = animap_raw([{'anilist_id': 1, 'ids': {'anidb': [23], 'mal': [1]}}], ANIME)
    data = animap.parse(raw)
    assert data.records[1].ids == {'anilist': 1, 'anidb': 23, 'tvdb': 100}
    assert data.as_of == '2026-12-28'


def test_several_anidb_ids_keep_only_a_shared_tvdb():
    raw = animap_raw([
        {'anilist_id': 1, 'ids': {'anidb': [23, 24], 'mal': [1]}},
        {'anilist_id': 2, 'ids': {'anidb': [23, 25], 'mal': [2]}},
        {'anilist_id': 3, 'ids': {'anidb': [23, 26], 'mal': [3]}},
    ], ANIME)
    records = animap.parse(raw).records
    assert records[1].ids == {'anilist': 1, 'tvdb': 100}
    assert records[2].ids == {'anilist': 2}
    assert records[3].ids == {'anilist': 3}


def test_several_mal_ids_in_one_entry_are_skipped():
    raw = animap_raw([{'anilist_id': 1, 'ids': {'anidb': [23], 'mal': [1, 2]}}], ANIME)
    assert animap.parse(raw).records == {}


def test_a_mal_id_in_two_entries_drops_the_conflicting_anilist_id():
    raw = animap_raw([{'anilist_id': 8, 'ids': {'anidb': [23], 'mal': [5]}},
                      {'anilist_id': 9, 'ids': {'anidb': [23], 'mal': [5]}}], ANIME)
    assert animap.parse(raw).records[5].ids == {'anidb': 23, 'tvdb': 100}


def test_entries_without_mal_bad_ids_and_junk_rows():
    raw = animap_raw([{'anilist_id': 1, 'ids': {'anidb': [23]}}, 'x', {'ids': 'x'},
                      {'anilist_id': 'a', 'ids': {'mal': [True, 'z', -1, 7]}}], ['junk', *ANIME])
    records = animap.parse(raw).records
    assert list(records) == [7] and records[7].ids == {}


def test_version_3_is_read_and_others_rejected():
    assert animap.parse(animap_raw([{'anilist_id': 1, 'ids': {'mal': [1]}}], version=3)).records[1].ids == {'anilist': 1}
    for bad in (1, 4, None):
        with pytest.raises(ValueError):
            animap.parse(animap_raw([], version=bad))


def test_animap_wrong_shape_raises():
    for raw in (b'[]', b'{"version": 2}', b'{"version": 2, "entries": {}, "anime": []}', b'{"version": 2, "entries": [], "anime": 3}'):
        with pytest.raises(ValueError):
            animap.parse(raw)


def test_mydublist_keeps_dubbed_ids_only():
    raw = json.dumps({'dubbed': [1, 5, 'x', -2, 5, None, True], 'partial': [99]}).encode()
    data = mydublist.parse(raw)
    assert sorted(data.records) == [1, 5]
    assert all(r.dubbed for r in data.records.values()) and data.as_of is None


def test_mydublist_wrong_shape_raises():
    for raw in (b'[1]', b'{"dubbed": 5}', b'{}'):
        with pytest.raises(ValueError):
            mydublist.parse(raw)
