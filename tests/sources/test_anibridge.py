import json

import pytest

from mappings.model import EpisodeRange
from mappings.sources import anibridge


def make(mapping, version='3.0.3') -> bytes:
    return json.dumps({'$meta': {'schema_version': version, 'generated_on': '2026-12-29T09:00:49Z'}, **mapping}).encode()


def one(mapping):
    return anibridge.parse(make(mapping)).records


def test_ids_season_and_range():
    records = one({'mal:5': {'anilist:50': {'1-13': '1-13'}, 'anidb:7:R': {'1-13': '1-13'}, 'tvdb_show:366263:s1': {'1-12': '15-26'},
                             'tmdb_show:99:s2': {'1-12': '1-12'}, 'imdb_movie:tt55': {'1': '1'}, 'tmdb_movie:8': {'1': '1'}}})
    record = records[5]
    assert record.ids == {'anilist': 50, 'anidb': 7, 'tvdb': 366263, 'tmdb_show': 99, 'tmdb_movie': 8, 'imdb': 'tt55'}
    assert record.tvdb_season == 1
    assert record.ranges == (EpisodeRange('tvdb', 366263, 1, 1, 12, 15, 26), EpisodeRange('tmdb_show', 99, 2, 1, 12, 1, 12))


def test_as_of_comes_from_meta():
    assert anibridge.parse(make({'mal:1': {'anilist:2': {}}})).as_of == '2026-12-29'


def test_anidb_only_with_scope_r():
    records = one({'mal:1': {'anidb:7:S': {'1': '1'}, 'anidb:8:O': {'1': '1'}, 'anilist:2': {}}})
    assert records[1].ids == {'anilist': 2}


def test_only_mal_keys_are_read():
    assert one({'anilist:1': {'mal:5': {'1': '1'}}, 'tvdb_show:3:s1': {'mal:5': {}}}) == {}


def test_open_ended_single_and_comma_shapes():
    records = one({'mal:1': {'tvdb_show:10:s1': {'1-12': '1-12', '14-': '13-', '20': '30'}},
                   'mal:2': {'tvdb_show:20:s1': {'1-12': '1-6,8-13', '13': '15,17'}}})
    assert records[1].ranges == (EpisodeRange('tvdb', 10, 1, 1, 12, 1, 12), EpisodeRange('tvdb', 10, 1, 14, None, 13, None),
                                 EpisodeRange('tvdb', 10, 1, 20, 20, 30, 30))
    assert records[2].ranges == (EpisodeRange('tvdb', 20, 1, 1, 6, 1, 6), EpisodeRange('tvdb', 20, 1, 7, 12, 8, 13))


def test_ratio_and_unfit_ranges_are_skipped():
    records = one({'mal:1': {'tvdb_show:10:s1': {'1-15': '1|15', '16-20': '1-10|-2', '21-22': '16,23,30', '23-': '1-5'}}})
    assert records[1].ranges == ()
    assert records[1].ids == {'tvdb': 10}


def test_junk_values_do_not_crash():
    records = one({'mal:1': {'tvdb_show:10:s1': {'a': 'b', '1-x': '1', '5-2': '1', '': ''}, 'tvdb_show:x:s1': {}, 'tmdb_show:3:x': 5,
                             'weird': {}, 'anilist:-4': {}}, 'mal:x': {}, 'mal:7': 'text'})
    assert records[1].ranges == () and records[1].ids == {'tvdb': 10, 'tmdb_show': 3}
    assert 7 not in records


def test_main_show_covers_most_episodes_and_prefers_regular_season():
    records = one({'mal:1': {'tvdb_show:1:s0': {'1-50': '1-50'}, 'tvdb_show:2:s1': {'1-12': '1-12'}, 'tvdb_show:3:s1': {'1-6': '1-6'}}})
    record = records[1]
    assert record.ids['tvdb'] == 2 and record.tvdb_season == 1
    assert {r.series_id for r in record.ranges} == {1, 2, 3}


def test_open_ended_beats_closed_and_season_zero_alone_still_claims():
    records = one({'mal:1': {'tvdb_show:1:s1': {'1-12': '1-12'}, 'tvdb_show:2:s2': {'1-': '1-'}},
                   'mal:2': {'tvdb_show:5:s0': {'1': '1'}}})
    assert records[1].ids['tvdb'] == 2 and records[1].tvdb_season == 2
    assert records[2].ids['tvdb'] == 5 and records[2].tvdb_season == 0


def test_version_must_be_major_3():
    for version in ('2.1.0', '4.0.0', None):
        with pytest.raises(ValueError):
            anibridge.parse(make({'mal:1': {}}, version=version))


def test_wrong_shape_raises():
    for raw in (b'[]', b'{"mal:1": {}}', b'{"$meta": []}', b'oops'):
        with pytest.raises(ValueError):
            anibridge.parse(raw)


def test_absolute_numbering_counts_all_seasons_of_a_show_and_uses_the_first_season():
    records = one({'mal:1': {'tvdb_show:1:s1': {'1-26': '1-26'}, 'tvdb_show:1:s2': {'27-52': '1-26'}, 'tvdb_show:1:s3': {'53-69': '1-17'},
                             'tvdb_show:2:s1': {'1-40': '1-40'}}})
    assert records[1].ids['tvdb'] == 1 and records[1].tvdb_season == 1
