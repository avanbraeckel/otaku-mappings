from mappings.sources import animeapi, fribb
import json
import pytest

HEADER = 'title\tanidb\tanilist\timdb\tkitsu\tmyanimelist\tsimkl\tthemoviedb\tthemoviedb_type\tthetvdb\ttrakt\ttrakt_may_invalid\ttrakt_type'


def tsv(*rows: str) -> bytes:
    return '\n'.join([HEADER, *rows]).encode()


def test_animeapi_reads_ids_and_quoted_title():
    raw = tsv('"""0"""\t10143\t102416\ttt123\t2371\t20707\t5\t48858\ttv\t77\t9\tFalse\tshows')
    record = animeapi.parse(raw).records[20707]
    assert record.title == '"0"'
    assert record.ids == {'anidb': 10143, 'anilist': 102416, 'imdb': 'tt123', 'kitsu': 2371, 'simkl': 5,
                          'tmdb_show': 48858, 'tvdb': 77, 'trakt': 9}


def test_animeapi_tmdb_needs_a_type_and_separates_movies():
    raw = tsv('A\t\t\t\t\t1\t\t100\t\t\t\t\t', 'B\t\t\t\t\t2\t\t200\tmovie\t\t\t\t', 'C\t\t\t\t\t3\t\t300\ttv\t\t\t\t')
    records = animeapi.parse(raw).records
    assert 'tmdb_show' not in records[1].ids and 'tmdb_movie' not in records[1].ids
    assert records[2].ids == {'tmdb_movie': 200}
    assert records[3].ids == {'tmdb_show': 300}


def test_animeapi_skips_possibly_invalid_trakt():
    raw = tsv('A\t\t\t\t\t1\t\t\t\t\t9\tTrue\tshows', 'B\t\t\t\t\t2\t\t\t\t\t9\t\tshows')
    records = animeapi.parse(raw).records
    assert 'trakt' not in records[1].ids
    assert records[2].ids['trakt'] == 9


def test_animeapi_ignores_bad_values_and_rows_without_mal():
    raw = tsv('A\tx\t-4\tnope\t0\t1\t1.5\t\t\t\t\t\t', 'B\t5\t\t\t\t\t\t\t\t\t\t\t', 'C\t\t\t\t\tabc\t\t\t\t\t\t\t')
    data = animeapi.parse(raw)
    assert list(data.records) == [1]
    assert data.records[1].ids == {}


def test_animeapi_without_mal_column_is_an_error():
    with pytest.raises(ValueError):
        animeapi.parse(b'<html>not found</html>')
    with pytest.raises(ValueError):
        animeapi.parse(b'\xff\xfe\x00')


def fribb_raw(*entries) -> bytes:
    return json.dumps(list(entries)).encode()


def test_fribb_reads_a_normal_entry():
    entry = {'type': 'TV', 'anidb_id': 1, 'anilist_id': 290, 'kitsu_id': 265, 'mal_id': 290, 'simkl_id': 3,
             'imdb_id': ['tt0286390'], 'themoviedb_id': {'tv': 26209}, 'tvdb_id': 72025, 'season': {'tvdb': 2, 'tmdb': 1}}
    record = fribb.parse(fribb_raw(entry)).records[290]
    assert record.ids == {'anidb': 1, 'anilist': 290, 'kitsu': 265, 'simkl': 3, 'tvdb': 72025,
                          'imdb': 'tt0286390', 'tmdb_show': 26209}
    assert (record.media_type, record.tvdb_season) == ('TV', 2)


def test_fribb_movie_ids_are_lists_and_several_are_ambiguous():
    one = {'mal_id': 1, 'themoviedb_id': {'movie': [55]}}
    many = {'mal_id': 2, 'themoviedb_id': {'movie': [55, 56]}, 'imdb_id': ['tt1', 'tt2']}
    records = fribb.parse(fribb_raw(one, many)).records
    assert records[1].ids == {'tmdb_movie': 55}
    assert records[2].ids == {}


def test_fribb_mal_list_shares_only_safe_ids():
    entry = {'mal_id': [10, 11], 'anilist_id': 5, 'tvdb_id': 7, 'type': 'MOVIE'}
    records = fribb.parse(fribb_raw(entry)).records
    assert records[10].ids == records[11].ids == {'tvdb': 7}
    assert records[10].media_type == 'MOVIE'


def test_fribb_survives_junk_entries():
    junk = ['x', None, 5, {'mal_id': None}, {'mal_id': 'abc'}, {'mal_id': 3, 'themoviedb_id': 'x', 'season': 'x',
            'type': 'WEIRD', 'imdb_id': 'bad', 'anilist_id': True}]
    records = fribb.parse(fribb_raw(*junk)).records
    assert list(records) == [3]
    assert records[3].ids == {} and records[3].media_type is None


def test_fribb_conflicting_duplicates_drop_the_id():
    records = fribb.parse(fribb_raw({'mal_id': 1, 'anilist_id': 5, 'tvdb_id': 9}, {'mal_id': 1, 'anilist_id': 6, 'tvdb_id': 9})).records
    assert records[1].ids == {'tvdb': 9}


def test_fribb_wrong_shape_raises():
    with pytest.raises(ValueError):
        fribb.parse(b'{"data": []}')
    with pytest.raises(ValueError):
        fribb.parse(b'[{"mal_id": 1}')
