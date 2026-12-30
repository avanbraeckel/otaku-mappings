import random

import pytest

from mappings.merge import merge, parse_overrides
from mappings.model import COLUMNS, EpisodeRange, Record, SourceData


def rec(mal_id, title=None, **fields):
    ids = fields.pop('ids', {})
    return Record(mal_id, ids=ids, title=title, **fields)


def src(name, *records):
    return SourceData(name, None, {r.mal_id: r for r in records})


def run(*sources, overrides=None, absolute=()):
    result = merge({s.name: s for s in sources}, overrides or {}, set(absolute))
    return result


def value(result, mal_id, column):
    return result.rows[mal_id].values[column]


def test_row_needs_claiming_source_and_title():
    result = run(src('animeapi', rec(1, 'A'), rec(2)), src('mydublist', rec(3, dubbed=True)),
                 src('tmdb', rec(4, 'T')))
    assert set(result.rows) == {1}
    assert any(f.check == 'merge.no_title' and '1 claimed' in f.message for f in result.findings)


def test_title_from_other_source_counts():
    result = run(src('fribb', rec(1)), src('offline_database', rec(1, 'Title')))
    assert value(result, 1, 'mal_title') == 'Title'


def test_every_column_present():
    result = run(src('animeapi', rec(1, 'A')))
    assert tuple(result.rows[1].values) == COLUMNS


def test_most_votes_wins_and_provenance():
    result = run(src('animap', rec(1, 'A', ids={'tvdb': 5})), src('anibridge', rec(1, ids={'tvdb': 6})),
                 src('animeapi', rec(1, ids={'tvdb': 6})), src('fribb', rec(1, ids={'tvdb': 6})),
                 src('offline_database', rec(1, 'A')))
    assert value(result, 1, 'thetvdb_id') == 6
    assert result.rows[1].provenance['thetvdb_id'] == ('anibridge', 'animeapi', 'fribb') or \
        set(result.rows[1].provenance['thetvdb_id']) == {'anibridge', 'animeapi', 'fribb'}


def test_copies_vote_once_so_tie_goes_to_rank():
    # animeapi + fribb copy each other: one vote, same as animap, and animap ranks first for anilist
    result = run(src('animap', rec(1, 'A', ids={'anilist': 10})),
                 src('animeapi', rec(1, ids={'anilist': 20})), src('fribb', rec(1, ids={'anilist': 20})))
    assert value(result, 1, 'anilist_id') == 10
    assert any(f.check == 'merge.ties.anilist' for f in result.findings)


def test_wikidata_wins_tie_but_never_creates_rows():
    result = run(src('animeapi', rec(1, 'A', ids={'imdb': 'tt1'})), src('wikidata', rec(1, ids={'imdb': 'tt2'}), rec(2, ids={'imdb': 'tt3'})))
    assert value(result, 1, 'imdb_id') == 'tt2'
    assert 2 not in result.rows


def test_weak_sources_never_outvote_real_ones():
    result = run(src('animeapi', rec(1, 'A', ids={'tvdb': 1})), src('tmdb', rec(1, ids={'tvdb': 2})),
                 src('prequel', rec(1, ids={'tvdb': 2})))
    assert value(result, 1, 'thetvdb_id') == 1
    filled = run(src('animeapi', rec(1, 'A')), src('tmdb', rec(1, ids={'tvdb': 2})))
    assert value(filled, 1, 'thetvdb_id') == 2


def test_override_beats_votes_and_null_empties():
    sources = (src('animeapi', rec(1, 'A', ids={'anilist': 5, 'trakt': 9})), src('fribb', rec(1, ids={'anilist': 5})))
    result = run(*sources, overrides={'1': {'anilist': 7, 'trakt': None, 'title': 'Fixed', 'note': 'x'}})
    assert value(result, 1, 'anilist_id') == 7 and value(result, 1, 'trakt_id') is None
    assert value(result, 1, 'mal_title') == 'Fixed'
    assert result.rows[1].provenance['anilist_id'] == ('override',)


def test_override_type_and_season():
    result = run(src('animeapi', rec(1, 'A', media_type='TV', ids={'tvdb': 3})),
                 overrides={'1': {'media_type': 'MOVIE', 'tvdb_season': 4}})
    assert value(result, 1, 'anime_media_type') == 'MOVIE' and value(result, 1, 'thetvdb_season') == 4


@pytest.mark.parametrize('overrides', [
    {'x': {}}, {'1': 5}, {'1': {'bogus': 1}}, {'1': {'anilist': 'a'}}, {'1': {'anilist': True}},
    {'1': {'imdb': 12}}, {'1': {'media_type': 'tv'}}, {'1': {'tvdb_season': 'b'}}, {'1': {'title': ''}},
])
def test_bad_overrides_raise(overrides):
    with pytest.raises(ValueError):
        parse_overrides(overrides)


def test_bad_override_names_mal_id():
    with pytest.raises(ValueError, match='MAL 77'):
        parse_overrides({'77': {'anilist': 'nope'}})


def test_unique_ids_most_votes_then_lowest_mal():
    result = run(src('animeapi', rec(1, 'A', ids={'kitsu': 5}), rec(2, 'B', ids={'kitsu': 5, })),
                 src('offline_database', rec(2, 'B', ids={'kitsu': 5}), rec(1, 'A')))
    # MAL 2 has two votes, MAL 1 one
    assert value(result, 2, 'kitsu_id') == 5 and value(result, 1, 'kitsu_id') is None


def test_unique_tie_goes_to_lowest_mal_and_loser_takes_next_candidate():
    result = run(src('offline_database', rec(1, 'A', ids={'kitsu': 5}), rec(2, 'B', ids={'kitsu': 5})),
                 src('animeapi', rec(2, ids={'kitsu': 8})))
    assert value(result, 1, 'kitsu_id') == 5
    assert value(result, 2, 'kitsu_id') == 8
    assert any(f.check == 'merge.unique_loser.kitsu' for f in result.findings)


def test_unique_override_wins_over_votes():
    result = run(src('offline_database', rec(1, 'A', ids={'anilist': 5}), rec(2, 'B')),
                 src('animeapi', rec(1, ids={'anilist': 5})), overrides={'2': {'anilist': 5}})
    assert value(result, 2, 'anilist_id') == 5 and value(result, 1, 'anilist_id') is None


def tv(series, season, start, end, ts, te):
    return EpisodeRange('tvdb', series, season, start, end, ts, te)


def test_anidb_goes_to_earliest_part():
    first = rec(10, 'S1', ids={'anidb': 7, 'tvdb': 1}, ranges=(tv(1, 1, 1, 12, 1, 12),))
    second = rec(5, 'S2', ids={'anidb': 7, 'tvdb': 1}, ranges=(tv(1, 1, 1, 12, 13, 24),))
    result = run(src('anibridge', first, second))
    assert value(result, 10, 'anidb_id') == 7 and value(result, 5, 'anidb_id') is None


def test_unique_result_independent_of_order():
    records = [rec(m, f'T{m}', ids={'anidb': 7 if m < 6 else 8, 'anilist': 1 + m % 2}) for m in range(1, 10)]
    base = run(src('animap', *records))
    for seed in range(5):
        shuffled = records[:]
        random.Random(seed).shuffle(shuffled)
        again = run(src('animap', *shuffled))
        assert {m: r.values for m, r in again.rows.items()} == {m: r.values for m, r in base.rows.items()}


def test_tmdb_choice_by_media_type():
    ids = {'tmdb_show': 1, 'tmdb_movie': 2, 'tvdb': 3}
    cases = {'MOVIE': (2, 'movie'), 'TV': (1, 'show'), 'ONA': (1, 'show')}
    for media_type, (tmdb, kind) in cases.items():
        result = run(src('animeapi', rec(1, 'A', media_type=media_type, ids=ids)))
        assert (value(result, 1, 'themoviedb_id'), value(result, 1, 'global_media_type')) == (tmdb, kind)


def test_ova_tmdb_choice():
    multi = run(src('animeapi', rec(1, 'A', media_type='OVA', episodes=3, ids={'tmdb_show': 1, 'tmdb_movie': 2, 'tvdb': 3})))
    assert value(multi, 1, 'themoviedb_id') == 1
    one_off = run(src('animeapi', rec(1, 'A', media_type='OVA', episodes=1, ids={'tmdb_show': 1, 'tmdb_movie': 2, 'tvdb': 3})))
    assert (value(one_off, 1, 'themoviedb_id'), value(one_off, 1, 'global_media_type')) == (2, 'movie')
    no_tvdb = run(src('animeapi', rec(1, 'A', media_type='SPECIAL', episodes=2, ids={'tmdb_show': 1, 'tmdb_movie': 2})))
    assert value(no_tvdb, 1, 'themoviedb_id') == 2


def test_global_type_falls_back_to_media_type():
    assert value(run(src('animeapi', rec(1, 'A', media_type='MOVIE'))), 1, 'global_media_type') == 'movie'
    assert value(run(src('animeapi', rec(1, 'A', media_type='TV'))), 1, 'global_media_type') == 'show'


def test_tvdb_is_a_number_never_a_label():
    result = run(src('animeapi', rec(1, 'A', media_type='MOVIE')))
    assert value(result, 1, 'thetvdb_id') is None


def test_season_part_and_episodes_from_ranges():
    one = rec(1, 'S1', episodes=14, ids={'tvdb': 9}, ranges=(tv(9, 1, 1, 14, 1, 14),))
    two = rec(2, 'S2', episodes=12, ids={'tvdb': 9}, ranges=(tv(9, 1, 1, 12, 15, 26),))
    three = rec(3, 'S3', episodes=10, ids={'tvdb': 9}, ranges=(tv(9, 1, 1, 10, 27, 36),))
    result = run(src('anibridge', three, one, two))
    assert [value(result, m, 'thetvdb_part') for m in (1, 2, 3)] == [1, 2, 3]
    assert value(result, 2, 'thetvdb_season') == 1
    assert value(result, 2, 'anime_media_episodes') == '1 - 12'
    assert value(result, 2, 'global_media_episodes') == '15 - 26'


def test_part_and_season_empty_without_tvdb():
    result = run(src('animeapi', rec(1, 'A', episodes=5)))
    assert value(result, 1, 'thetvdb_season') is None and value(result, 1, 'thetvdb_part') is None
    assert value(result, 1, 'anime_media_episodes') == '1 - 5'
    assert value(result, 1, 'global_media_episodes') == '1 - 5'


def test_absolute_numbering():
    r = rec(21, 'One Piece', episodes=1100, ids={'tvdb': 3}, tvdb_season=1, ranges=(tv(3, 1, 1, 100, 1, 100),))
    result = run(src('fribb', r), absolute={21})
    assert value(result, 21, 'thetvdb_season') == 'a'
    assert value(result, 21, 'anime_media_episodes') == value(result, 21, 'global_media_episodes') == '1 - 1100'


def test_airing_open_range_and_unknown_count():
    open_range = rec(1, 'A', episodes=6, ids={'tvdb': 9}, ranges=(tv(9, 2, 1, None, 1, None),))
    unknown = rec(2, 'B', ids={'tvdb': 8}, ranges=(tv(8, 2, 1, None, 5, None),))
    result = run(src('anibridge', open_range, unknown))
    assert value(result, 1, 'global_media_episodes') == '1 - 6'
    assert value(result, 2, 'anime_media_episodes') is None


def test_dub_and_scalar_fields_prefer_offline_database():
    result = run(src('animeapi', rec(1, 'Other', status='ONGOING')),
                 src('offline_database', rec(1, 'Main', status='FINISHED', duration=1400, score=8.0,
                                             picture='1/2.jpg', media_type='TV')),
                 src('mydublist', rec(1, dubbed=True)))
    values = result.rows[1].values
    assert (values['mal_title'], values['status'], values['mal_dub_id']) == ('Main', 'FINISHED', 1)
    assert (values['duration'], values['score'], values['mal_picture'], values['anime_media_type']) == (1400, 8.0, '1/2.jpg', 'TV')
    assert value(run(src('animeapi', rec(2, 'X'))), 2, 'mal_dub_id') is None


def test_findings_are_summarised():
    records = [rec(m, f'T{m}', ids={'trakt': m}) for m in range(1, 200)]
    result = run(src('animeapi', *records))
    singles = [f for f in result.findings if f.check == 'merge.single_source']
    assert len(singles) == 1 and 'trakt 199' in singles[0].message
    assert len(result.findings) < 10


def test_same_result_with_shuffled_sources():
    a = [rec(m, f'T{m}', ids={'anilist': m % 4 + 1, 'tvdb': m % 3 + 1}) for m in range(1, 30)]
    b = [rec(m, ids={'anilist': m % 5 + 1, 'tvdb': m % 3 + 1}) for m in range(1, 30)]
    first = merge({'animeapi': src('animeapi', *a), 'fribb': src('fribb', *b)}, {}, set())
    second = merge({'fribb': src('fribb', *reversed(b)), 'animeapi': src('animeapi', *reversed(a))}, {}, set())
    assert {m: (r.values, r.provenance) for m, r in first.rows.items()} == {m: (r.values, r.provenance) for m, r in second.rows.items()}
