from datetime import date

from mappings.model import Record, Row, SourceData
from mappings.prequels import inherit_show_ids
from mappings.titles import strip_season_marker

TODAY = date(2026, 12, 30)


def row(title, media='TV', status='FINISHED', tmdb=None, tvdb=None, imdb=None, kind='show'):
    return Row({'mal_title': title, 'anime_media_type': media, 'status': status,
                'global_media_type': kind if tmdb else None, 'themoviedb_id': tmdb,
                'thetvdb_id': tvdb, 'imdb_id': imdb, 'thetvdb_season': 3})


def offline(**years_and_synonyms):
    """mal_id -> (year, synonyms)"""
    records = {int(k[1:]): Record(mal_id=int(k[1:]), year=v[0], synonyms=tuple(v[1]))
               for k, v in years_and_synonyms.items()}
    return {'offline_database': SourceData('offline_database', None, records)}


def run(rows, sources, **kw):
    return inherit_show_ids(rows, sources, today=TODAY, **kw)


FULL = dict(tmdb=100, tvdb=200, imdb='tt1')


def test_sequel_takes_all_three():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', status='ONGOING')}
    data = run(rows, offline(m1=(2022, []), m2=(2026, [])))
    assert data.name == 'prequel'
    assert data.records[2].ids == {'tmdb_show': 100, 'tvdb': 200, 'imdb': 'tt1'}


def test_only_missing_ids_returned_and_never_season_or_ranges():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', status='ONGOING', tmdb=100)}
    rec = run(rows, offline(m1=(2022, []), m2=(2026, []))).records[2]
    assert rec.ids == {'tvdb': 200, 'imdb': 'tt1'}
    assert rec.tvdb_season is None and rec.ranges == ()


def test_nothing_missing_nothing_returned():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', status='ONGOING', **FULL)}
    assert run(rows, offline(m1=(2022, []), m2=(2026, []))) is None


def test_two_earlier_seasons_that_agree():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', **FULL),
            3: row('Kaiju Hunters 3rd Season', status='ONGOING')}
    data = run(rows, offline(m1=(2022, []), m2=(2024, []), m3=(2026, [])))
    assert data.records[3].ids['tmdb_show'] == 100


def test_disagreeing_id_is_skipped_but_others_copied():
    rows = {1: row('Kaiju Hunters', tmdb=100, tvdb=200, imdb='tt1'),
            2: row('Kaiju Hunters 2nd Season', tmdb=100, tvdb=200, imdb='tt2'),
            3: row('Kaiju Hunters 3rd Season', status='ONGOING')}
    ids = run(rows, offline(m1=(2022, []), m2=(2024, []), m3=(2026, []))).records[3].ids
    assert ids == {'tmdb_show': 100, 'tvdb': 200}


def test_two_different_shows_with_that_title_means_nothing():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters', tmdb=101, tvdb=201, imdb='tt9'),
            3: row('Kaiju Hunters 2nd Season', status='ONGOING')}
    assert run(rows, offline(m1=(1990, []), m2=(2022, []), m3=(2026, []))) is None


def test_title_without_marker_is_out_of_scope():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters: Rising', status='ONGOING')}
    assert run(rows, offline(m1=(2022, []), m2=(2026, []))) is None


def test_first_season_marker_is_not_a_sequel():
    rows = {1: row('Fruits Basket', **FULL), 2: row('Fruits Basket 1st Season', status='ONGOING')}
    assert run(rows, offline(m1=(2001, []), m2=(2026, []))) is None


def test_remake_season_two_does_not_take_the_original():
    rows = {1: row('Fruits Basket', **FULL), 2: row('Fruits Basket 1st Season', tmdb=300, tvdb=400, imdb='tt3'),
            3: row('Fruits Basket 2nd Season', status='ONGOING')}
    assert run(rows, offline(m1=(2001, []), m2=(2019, []), m3=(2026, []))) is None


def test_synonym_of_target_does_not_count():
    rows = {1: row('Ranma 1/2', **FULL), 2: row('Ranma 1/2 (2024)', status='ONGOING')}
    assert run(rows, offline(m1=(1989, []), m2=(2024, ['Ranma 1/2 Season 2']))) is None


def test_synonym_of_prequel_counts():
    rows = {1: row('Shingeki no Kyojin', **FULL), 2: row('Attack on Titan Season 2', status='ONGOING')}
    data = run(rows, offline(m1=(2013, ['Attack on Titan']), m2=(2026, [])))
    assert data.records[2].ids['tmdb_show'] == 100


def test_prequel_must_be_older():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', status='ONGOING')}
    assert run(rows, offline(m1=(2026, []), m2=(2022, []))) is None
    assert run(rows, offline(m1=(2026, []))) is None  # target year unknown


def test_movie_prequel_and_movie_tmdb_ids_ignored():
    rows = {1: row('Kaiju Hunters', media='MOVIE', **FULL), 2: row('Kaiju Hunters 2nd Season', status='ONGOING')}
    assert run(rows, offline(m1=(2022, []), m2=(2026, []))) is None
    rows = {1: row('Kaiju Hunters', kind='movie', **FULL), 2: row('Kaiju Hunters 2nd Season', status='ONGOING')}
    assert run(rows, offline(m1=(2022, []), m2=(2026, []))) is None


def test_only_tv_and_ona_targets():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', media='OVA', status='ONGOING'),
            3: row('Kaiju Hunters 3rd Season', media='MOVIE', status='ONGOING')}
    assert run(rows, offline(m1=(2022, []), m2=(2026, []), m3=(2026, []))) is None
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', media='ONA', status='ONGOING')}
    assert run(rows, offline(m1=(2022, []), m2=(2026, []))) is not None


def test_age_rule():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season')}
    assert run(rows, offline(m1=(2015, []), m2=(2019, []))) is None
    assert run(rows, offline(m1=(2015, []), m2=(2023, []))) is not None
    assert run(rows, offline(m1=(2015, []), m2=(2022, []))) is None
    assert run(rows, offline(m1=(2015, []), m2=(2019, [])), max_age_years=None) is not None
    rows[2] = row('Kaiju Hunters 2nd Season', status='UPCOMING')
    assert run(rows, offline(m1=(2015, []), m2=(2027, []))) is not None


def test_target_with_a_different_show_id_is_left_alone():
    rows = {1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', status='ONGOING', tmdb=555)}
    assert run(rows, offline(m1=(2022, []), m2=(2026, []))) is None


def test_tvdb_labels_are_not_missing_and_not_copied():
    rows = {1: row('Kaiju Hunters', tmdb=100, tvdb='movie', imdb='tt1'),
            2: row('Kaiju Hunters 2nd Season', status='ONGOING'),
            3: row('Kaiju Hunters 3rd Season', status='ONGOING', tvdb='OVA')}
    data = run(rows, offline(m1=(2022, []), m2=(2026, []), m3=(2026, [])))
    assert data.records[2].ids == {'tmdb_show': 100, 'imdb': 'tt1'}
    assert data.records[3].ids == {'tmdb_show': 100, 'imdb': 'tt1'}


def test_prequel_without_show_tmdb_id_gives_nothing():
    rows = {1: row('Kaiju Hunters', tvdb=200, imdb='tt1'), 2: row('Kaiju Hunters 2nd Season', status='ONGOING')}
    assert run(rows, offline(m1=(2022, []), m2=(2026, []))) is None


def test_works_without_offline_database():
    assert run({1: row('Kaiju Hunters', **FULL), 2: row('Kaiju Hunters 2nd Season', status='ONGOING')}, {}) is None


def test_strip_markers():
    assert strip_season_marker('Fruits Basket 2nd Season') == 'Fruits Basket'
    assert strip_season_marker('Fruits Basket 1st Season') is None
    assert strip_season_marker('Fruits Basket 1st Season', allow_first=True) == 'Fruits Basket'
    assert strip_season_marker('Digimon Adventure:') is None
    assert strip_season_marker('Kaiju Hunters Part 2') == 'Kaiju Hunters'
