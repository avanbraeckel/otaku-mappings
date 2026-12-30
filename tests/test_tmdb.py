import json
from datetime import date, timedelta

import pytest

from mappings.model import Record
from mappings.tmdb import Response, fill_external_ids, search_missing, strip_season_marker, titles_match

TODAY = date(2026, 12, 30)
KEY = 'abcdef0123456789abcdef0123456789'


def show(tmdb_id, name, year, genres=(16, 35), original=None):
    return {'id': tmdb_id, 'name': name, 'original_name': original or name,
            'first_air_date': f'{year}-04-01', 'genre_ids': list(genres)}


def movie(tmdb_id, title, year, genres=(16,), original=None):
    return {'id': tmdb_id, 'title': title, 'original_title': original or title,
            'release_date': f'{year}-07-01', 'genre_ids': list(genres)}


class FakeTmdb:
    """Answers searches by exact query text and external_ids by path."""

    def __init__(self, tv=None, movies=None, external=None, status=200, headers=None):
        self.tv, self.movies = tv or {}, movies or {}
        self.external = external or {}
        self.status, self.headers = status, headers or {}
        self.calls = []

    def __call__(self, path, params, api_key):
        self.calls.append((path, dict(params), api_key))
        if self.status != 200:
            return Response(self.status, self.headers, None)
        if path == '/search/tv':
            return Response(200, {}, {'results': self.tv.get(params['query'], [])})
        if path == '/search/movie':
            return Response(200, {}, {'results': self.movies.get(params['query'], [])})
        return Response(200, {}, self.external.get(path, {}))

    def searches(self):
        return [c for c in self.calls if c[0].startswith('/search')]


EXTERNAL = {'/tv/100/external_ids': {'id': 100, 'imdb_id': 'tt1234567', 'tvdb_id': 4242},
            '/tv/101/external_ids': {'id': 101, 'imdb_id': '', 'tvdb_id': None},
            '/movie/200/external_ids': {'id': 200, 'imdb_id': 'tt7654321', 'tvdb_id': 999}}


def rec(mal_id, title, year=2026, media_type='TV', status='ONGOING', synonyms=()):
    return Record(mal_id=mal_id, title=title, year=year, media_type=media_type,
                  status=status, synonyms=tuple(synonyms))


def run(tmp_path, wanted, fake, key=KEY, **kw):
    sleeps = []
    result = search_missing(wanted, key, tmp_path / 'cache.json', kw.pop('today', TODAY),
                            get=fake, sleep=sleeps.append, **kw)
    return result, sleeps


def ids_of(result, mal_id):
    data = result[0] if isinstance(result, tuple) else result
    return data.records[mal_id].ids if data and mal_id in data.records else None


# Matching

def test_exact_match_returns_all_ids(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Frieren')], fake)
    assert ids_of(result, 1) == {'tmdb_show': 100, 'tvdb': 4242, 'imdb': 'tt1234567'}
    assert result[0].name == 'tmdb'


def test_empty_external_ids_are_left_out(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(101, 'Frieren', 2026)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Frieren')], fake)
    assert ids_of(result, 1) == {'tmdb_show': 101}


def test_title_normalised(tmp_path):
    fake = FakeTmdb(tv={'Re:Zero - Starting Life': [show(100, 'Re:ZERO -Starting Life!', 2026)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Re:Zero - Starting Life')], fake)
    assert ids_of(result, 1)['tmdb_show'] == 100


def test_matches_original_name_with_synonym(tmp_path):
    cand = show(100, 'Frieren: Beyond Journey', 2026, original='葬送のフリーレン')
    fake = FakeTmdb(tv={'Sousou no Frieren': [cand], '葬送のフリーレン': [cand]}, external=EXTERNAL)
    wanted = [rec(1, 'Sousou no Frieren', synonyms=['葬送のフリーレン'])]
    result, _ = run(tmp_path, wanted, fake)
    assert ids_of(result, 1)['tmdb_show'] == 100


def test_cjk_title_exact_only(tmp_path):
    fake = FakeTmdb(tv={'薬屋のひとりごと': [show(100, '薬屋のひとりごと', 2026),
                                        show(101, '薬屋のひとりごと2', 2026)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, '薬屋のひとりごと')], fake)
    assert ids_of(result, 1)['tmdb_show'] == 100


def test_wrong_year_no_match(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2019)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Frieren')], fake)
    assert ids_of(result, 1) is None


def test_year_one_off_needs_exact_title(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2025)],
                        'Long Named Show Here': [show(101, 'Long Named Show Here!', 2025)]},
                    external=EXTERNAL)
    wanted = [rec(1, 'Frieren'), rec(2, 'Long Named Show Here')]
    result, _ = run(tmp_path, wanted, fake)
    assert ids_of(result, 1)['tmdb_show'] == 100
    assert ids_of(result, 2)['tmdb_show'] == 101  # punctuation only, still exact once normalised
    fake = FakeTmdb(tv={'Long Named Show Heres': [show(101, 'Long Named Show Here', 2025)]})
    result, _ = run(tmp_path / 'b', [rec(3, 'Long Named Show Heres')], fake)
    assert ids_of(result, 3) is None


def test_near_title_needs_same_year(tmp_path):
    cand = show(100, 'The Quiet Island Chronicle', 2026)
    fake = FakeTmdb(tv={'Quiet Island Chronicle': [cand]}, external=EXTERNAL)
    assert titles_match('Quiet Island Chronicles', 'Quiet Island Chronicle')
    result, _ = run(tmp_path, [rec(1, 'Quiet Island Chronicles')], FakeTmdb(
        tv={'Quiet Island Chronicles': [show(100, 'Quiet Island Chronicle', 2026)]}, external=EXTERNAL))
    assert ids_of(result, 1)['tmdb_show'] == 100
    result, _ = run(tmp_path / 'b', [rec(2, 'Quiet Island Chronicles', year=2025)], FakeTmdb(
        tv={'Quiet Island Chronicles': [show(100, 'Quiet Island Chronicle', 2026)]}, external=EXTERNAL))
    assert ids_of(result, 2) is None


def test_near_title_never_crosses_season_numbers():
    assert not titles_match('Mob Psycho 100 II', 'Mob Psycho 100 III')
    assert not titles_match('Some Long Show Season 2', 'Some Long Show Season 3')


def test_non_animation_rejected(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026, genres=(18,))]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Frieren')], fake)
    assert ids_of(result, 1) is None


def test_two_good_candidates_no_match(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026), show(101, 'Frieren', 2026)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Frieren')], fake)
    assert ids_of(result, 1) is None
    assert not [c for c in fake.calls if 'external_ids' in c[0]]


def test_movie_uses_movie_search_and_id(tmp_path):
    fake = FakeTmdb(tv={'Suzume': [show(100, 'Suzume', 2026)]},
                    movies={'Suzume': [movie(200, 'Suzume', 2026)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Suzume', media_type='MOVIE')], fake)
    assert ids_of(result, 1) == {'tmdb_movie': 200, 'imdb': 'tt7654321'}
    assert all(c[0] != '/search/tv' for c in fake.calls)


def test_show_never_takes_a_movie(tmp_path):
    fake = FakeTmdb(movies={'Suzume': [movie(200, 'Suzume', 2026)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Suzume')], fake)
    assert ids_of(result, 1) is None


def test_ova_and_special_skipped(tmp_path):
    fake = FakeTmdb()
    run(tmp_path, [rec(1, 'X', media_type='OVA'), rec(2, 'Y', media_type='SPECIAL')], fake)
    assert fake.calls == []


# Sequels

def test_sequel_matches_earlier_show(tmp_path):
    fake = FakeTmdb(tv={'Kaiju Hunters': [show(100, 'Kaiju Hunters', 2022)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Kaiju Hunters 2nd Season', year=2026)], fake)
    assert ids_of(result, 1)['tmdb_show'] == 100


def test_sequel_with_two_candidates_no_match(tmp_path):
    fake = FakeTmdb(tv={'Kaiju Hunters': [show(100, 'Kaiju Hunters', 2022), show(101, 'Kaiju Hunters', 2018)]},
                    external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Kaiju Hunters 2nd Season', year=2026)], fake)
    assert ids_of(result, 1) is None


def test_sequel_needs_exact_base_title(tmp_path):
    fake = FakeTmdb(tv={'Kaiju Hunters': [show(100, 'Kaiju Hunters Academy', 2022)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Kaiju Hunters 2nd Season', year=2026)], fake)
    assert ids_of(result, 1) is None


def test_sequel_rejects_same_year_non_animation_and_far_past(tmp_path):
    fake = FakeTmdb(tv={'Kaiju Hunters': [show(100, 'Kaiju Hunters', 2026)]}, external=EXTERNAL)
    assert ids_of(run(tmp_path, [rec(1, 'Kaiju Hunters 2nd Season')], fake)[0], 1) is None
    fake = FakeTmdb(tv={'Kaiju Hunters': [show(100, 'Kaiju Hunters', 2020, genres=(18,))]}, external=EXTERNAL)
    assert ids_of(run(tmp_path / 'b', [rec(1, 'Kaiju Hunters 2nd Season')], fake)[0], 1) is None
    fake = FakeTmdb(tv={'Kaiju Hunters': [show(100, 'Kaiju Hunters', 1960)]}, external=EXTERNAL)
    assert ids_of(run(tmp_path / 'c', [rec(1, 'Kaiju Hunters 2nd Season')], fake)[0], 1) is None


def test_sequel_not_for_movies(tmp_path):
    fake = FakeTmdb(movies={'Kaiju Hunters': [movie(200, 'Kaiju Hunters', 2022)]}, external=EXTERNAL)
    result, _ = run(tmp_path, [rec(1, 'Kaiju Hunters Part 2', year=2026, media_type='MOVIE')], fake)
    assert ids_of(result, 1) is None


@pytest.mark.parametrize('title,base', [
    ('X 2nd Season', 'X Show'), ('X Show Season 3', 'X Show'), ('X Show: Final Season', 'X Show'),
    ('X Show Part 2', 'X Show'), ('X Show 3rd Season', 'X Show'), ('X Show S2', 'X Show'),
    ('X Show 第2期', 'X Show'), ('X Show 2期', 'X Show'),
])
def test_season_markers(title, base):
    expected = 'X' if title == 'X 2nd Season' else base
    result = strip_season_marker(title)
    assert result == expected or (title == 'X 2nd Season' and result is None)  # 'X' is too short


def test_no_marker_no_strip():
    assert strip_season_marker('Mob Psycho 100') is None
    assert strip_season_marker('Re:Zero') is None
    assert strip_season_marker('Fate/Zero 2') is None


# Order and limits

def test_order_airing_upcoming_then_newest(tmp_path):
    fake = FakeTmdb()
    wanted = [rec(5, 'Old', status='FINISHED'), rec(9, 'New', status='FINISHED'),
              rec(3, 'Soon', status='UPCOMING'), rec(1, 'Now', status='ONGOING')]
    run(tmp_path, wanted, fake)
    assert [c[1]['query'] for c in fake.searches()] == ['Now', 'Soon', 'New', 'Old']


def test_max_lookups_caps_requests(tmp_path):
    fake = FakeTmdb()
    wanted = [rec(i, f'Show {i}') for i in range(1, 11)]
    run(tmp_path, wanted, fake, max_lookups=3)
    assert len(fake.calls) == 3


def test_delay_between_requests(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    _, sleeps = run(tmp_path, [rec(1, 'Frieren')], fake)
    assert sleeps and all(s > 0 for s in sleeps)


# Cache

def cache_file(tmp_path):
    return json.loads((tmp_path / 'cache.json').read_text())


def test_cache_written_sorted_and_without_key(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(2, 'Nothing'), rec(1, 'Frieren')], fake)
    text = (tmp_path / 'cache.json').read_text()
    assert KEY not in text
    assert list(json.loads(text)) == sorted(json.loads(text))
    assert not list(tmp_path.glob('*.tmp'))


def test_cached_match_skips_requests(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren')], fake)
    again = FakeTmdb()
    result, _ = run(tmp_path, [rec(1, 'Frieren')], again, today=TODAY + timedelta(days=179))
    assert again.calls == []
    assert ids_of(result, 1)['tmdb_show'] == 100


def test_match_rechecked_after_180_days(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren')], fake)
    again = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren')], again, today=TODAY + timedelta(days=180))
    assert again.searches()


def test_failed_recheck_keeps_old_match(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren')], fake)
    result, _ = run(tmp_path, [rec(1, 'Frieren')], FakeTmdb(status=500), today=TODAY + timedelta(days=200))
    assert ids_of(result, 1)['tmdb_show'] == 100


@pytest.mark.parametrize('status,days_ok,days_retry', [('ONGOING', 6, 7), ('UPCOMING', 6, 7),
                                                       ('FINISHED', 59, 60)])
def test_miss_retry_windows(tmp_path, status, days_ok, days_retry):
    wanted = [rec(1, 'Ghost', status=status)]
    run(tmp_path, wanted, FakeTmdb())
    quiet = FakeTmdb()
    run(tmp_path, wanted, quiet, today=TODAY + timedelta(days=days_ok))
    assert quiet.calls == []
    retry = FakeTmdb()
    run(tmp_path, wanted, retry, today=TODAY + timedelta(days=days_retry))
    assert retry.searches()


def test_changed_title_or_year_invalidates(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren')], fake)
    for changed in (rec(1, 'Frieren Renamed'), rec(1, 'Frieren', year=2027)):
        again = FakeTmdb()
        result, _ = run(tmp_path, [changed], again)
        assert again.searches()
        assert ids_of(result, 1) is None


def test_cached_matches_returned_without_key(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren')], fake)
    never = FakeTmdb()
    (result, findings), _ = run(tmp_path, [rec(1, 'Frieren')], never, key=None, today=TODAY + timedelta(days=400))
    assert never.calls == []
    assert ids_of(result, 1)['tmdb_show'] == 100
    assert len(findings) == 1 and not findings[0].blocking


# Key and failures

def test_no_key(tmp_path):
    fake = FakeTmdb()
    for key in (None, ''):
        data, findings = search_missing([rec(1, 'Frieren')], key, tmp_path / 'c.json', TODAY, get=fake)
        assert data is None
        assert len(findings) == 1 and not findings[0].blocking and not findings[0].attention
    assert fake.calls == []


def test_401_stops_without_crash(tmp_path):
    fake = FakeTmdb(status=401)
    (result, findings), _ = run(tmp_path, [rec(i, f'S{i}') for i in range(5)], fake)
    assert len(fake.calls) == 1
    assert any('401' in f.message and f.attention for f in findings)
    assert not any(f.blocking for f in findings)
    assert KEY not in json.dumps([f.message for f in findings])


def test_401_still_returns_cached(tmp_path):
    ok = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren')], ok)
    (result, _), _ = run(tmp_path, [rec(1, 'Frieren'), rec(2, 'New')], FakeTmdb(status=401))
    assert ids_of(result, 1)['tmdb_show'] == 100


def test_429_waits_for_retry_after_then_retries(tmp_path):
    state = {'n': 0}
    inner = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)

    def flaky(path, params, api_key):
        state['n'] += 1
        if state['n'] == 1:
            return Response(429, {'retry-after': '7'}, None)
        return inner(path, params, api_key)

    result, sleeps = run(tmp_path, [rec(1, 'Frieren')], flaky)
    assert 7 in sleeps
    assert ids_of(result, 1)['tmdb_show'] == 100


def test_repeated_429_is_not_cached_as_miss(tmp_path):
    fake = FakeTmdb(status=429, headers={'retry-after': '1'})
    run(tmp_path, [rec(1, 'Frieren')], fake)
    assert '1' not in cache_file(tmp_path)['searches']


def test_five_failures_in_a_row_stop(tmp_path):
    fake = FakeTmdb(status=500)
    (_, findings), _ = run(tmp_path, [rec(i, f'Show {i}') for i in range(1, 20)], fake)
    assert len(fake.calls) == 5
    assert any('5 requests in a row' in f.message for f in findings)
    assert not any(f.blocking for f in findings)


def test_success_resets_failure_count(tmp_path):
    state = {'n': 0}

    def alternating(path, params, api_key):
        state['n'] += 1
        return Response(500 if state['n'] % 2 else 200, {}, {'results': []})

    wanted = [rec(i, f'Show {i}') for i in range(1, 13)]
    (_, findings), _ = run(tmp_path, wanted, alternating)
    assert state['n'] >= 12
    assert not any('in a row' in f.message for f in findings)


def test_key_never_leaks(tmp_path):
    def exploding(path, params, api_key):
        raise RuntimeError(f'https://api.themoviedb.org/3{path}?api_key={api_key}')

    (result, findings), _ = run(tmp_path, [rec(i, f'Show {i}') for i in range(1, 8)], exploding)
    blob = json.dumps([(f.check, f.message) for f in findings])
    assert KEY not in blob
    assert KEY not in (tmp_path / 'cache.json').read_text()
    ok = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    (_, findings), _ = run(tmp_path / 'ok', [rec(1, 'Frieren')], ok)
    assert KEY not in json.dumps([f.message for f in findings])
    assert KEY not in (tmp_path / 'ok' / 'cache.json').read_text()
    assert all(c[1].get('query') != KEY for c in ok.calls)


# fill_external_ids

def have(mal_id, status='ONGOING', media_type='TV', **ids):
    return Record(mal_id=mal_id, ids=ids, status=status, media_type=media_type)


def fill(tmp_path, wanted, fake, key=KEY, **kw):
    sleeps = []
    return fill_external_ids(wanted, key, tmp_path / 'cache.json', kw.pop('today', TODAY),
                             get=fake, sleep=sleeps.append, **kw)


def test_fill_show_gets_imdb_and_tvdb(tmp_path):
    fake = FakeTmdb(external=EXTERNAL)
    data, _ = fill(tmp_path, [have(1, tmdb_show=100)], fake)
    assert data.name == 'tmdb'
    assert data.records[1].ids == {'imdb': 'tt1234567', 'tvdb': 4242}


def test_fill_movie_has_no_tvdb(tmp_path):
    fake = FakeTmdb(external=EXTERNAL)
    data, _ = fill(tmp_path, [have(1, media_type='MOVIE', tmdb_movie=200)], fake)
    assert data.records[1].ids == {'imdb': 'tt7654321'}
    assert fake.calls[0][0] == '/movie/200/external_ids'


def test_fill_only_returns_what_is_missing(tmp_path):
    fake = FakeTmdb(external=EXTERNAL)
    data, _ = fill(tmp_path, [have(1, tmdb_show=100, imdb='tt1')], fake)
    assert data.records[1].ids == {'tvdb': 4242}
    data, _ = fill(tmp_path / 'b', [have(1, tmdb_show=100, imdb='tt1', tvdb=5)], FakeTmdb(external=EXTERNAL))
    assert data.records == {}


def test_fill_skips_records_with_nothing_missing_or_no_tmdb_id(tmp_path):
    fake = FakeTmdb(external=EXTERNAL)
    fill(tmp_path, [have(1, tmdb_show=100, imdb='tt1', tvdb=5), have(2, imdb='tt2')], fake)
    assert fake.calls == []


def test_fill_includes_ova_and_special(tmp_path):
    fake = FakeTmdb(external=EXTERNAL)
    data, _ = fill(tmp_path, [have(1, media_type='OVA', tmdb_show=100)], fake)
    assert data.records[1].ids == {'imdb': 'tt1234567', 'tvdb': 4242}


def test_fill_seasons_share_one_lookup(tmp_path):
    fake = FakeTmdb(external=EXTERNAL)
    data, _ = fill(tmp_path, [have(1, tmdb_show=100), have(2, tmdb_show=100), have(3, tmdb_show=100)], fake)
    assert len(fake.calls) == 1
    assert all(data.records[i].ids['imdb'] == 'tt1234567' for i in (1, 2, 3))


def test_fill_movie_and_show_with_same_number_are_separate(tmp_path):
    external = {'/tv/100/external_ids': {'imdb_id': 'tt1', 'tvdb_id': 7},
                '/movie/100/external_ids': {'imdb_id': 'tt2'}}
    data, _ = fill(tmp_path, [have(1, tmdb_show=100), have(2, media_type='MOVIE', tmdb_movie=100)],
                   FakeTmdb(external=external))
    assert data.records[1].ids['imdb'] == 'tt1'
    assert data.records[2].ids == {'imdb': 'tt2'}


def test_fill_order_and_budget(tmp_path):
    fake = FakeTmdb(external=EXTERNAL)
    wanted = [have(5, status='FINISHED', tmdb_show=105), have(9, status='FINISHED', tmdb_show=109),
              have(3, status='UPCOMING', tmdb_show=103), have(1, tmdb_show=101)]
    fill(tmp_path, wanted, fake, max_lookups=3)
    assert [c[0] for c in fake.calls] == ['/tv/101/external_ids', '/tv/103/external_ids', '/tv/109/external_ids']


def test_fill_cache_windows(tmp_path):
    wanted = [have(1, tmdb_show=100), have(2, tmdb_show=101)]
    fill(tmp_path, wanted, FakeTmdb(external={'/tv/100/external_ids': {'imdb_id': 'tt1'},
                                              '/tv/101/external_ids': {'imdb_id': '', 'tvdb_id': None}}))
    quiet = FakeTmdb()
    data, _ = fill(tmp_path, wanted, quiet, today=TODAY + timedelta(days=29))
    assert quiet.calls == [] and data.records[1].ids == {'imdb': 'tt1'}
    day30 = FakeTmdb()
    fill(tmp_path, wanted, day30, today=TODAY + timedelta(days=30))
    assert [c[0] for c in day30.calls] == ['/tv/101/external_ids']
    day180 = FakeTmdb()
    fill(tmp_path, wanted, day180, today=TODAY + timedelta(days=180))
    assert len(day180.calls) == 2


def test_fill_cached_without_key(tmp_path):
    fill(tmp_path, [have(1, tmdb_show=100)], FakeTmdb(external=EXTERNAL))
    never = FakeTmdb()
    (data, findings) = fill(tmp_path, [have(1, tmdb_show=100)], never, key=None, today=TODAY + timedelta(days=400))
    assert never.calls == [] and data.records[1].ids['imdb'] == 'tt1234567'
    assert findings == []  # search_missing already says there is no key
    data, findings = fill(tmp_path / 'empty', [have(1, tmdb_show=100)], never, key=None)
    assert data is None and findings == []


def test_fill_sections_keep_each_others_content(tmp_path):
    search = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren')], search)
    fill(tmp_path, [have(2, tmdb_show=100)], FakeTmdb(external=EXTERNAL))
    cache = cache_file(tmp_path)
    assert '1' in cache['searches'] and 'tv:100' in cache['external_ids']
    run(tmp_path, [rec(3, 'Other')], FakeTmdb())
    cache = cache_file(tmp_path)
    assert 'tv:100' in cache['external_ids'] and '1' in cache['searches']


def test_old_flat_cache_still_read(tmp_path):
    old = {'1': {'title': 'Frieren', 'year': 2026, 'media_type': 'TV', 'checked': TODAY.isoformat(),
                 'ids': {'tmdb_show': 100}}}
    (tmp_path / 'cache.json').write_text(json.dumps(old))
    never = FakeTmdb()
    result, _ = run(tmp_path, [rec(1, 'Frieren')], never)
    assert never.calls == [] and ids_of(result, 1) == {'tmdb_show': 100}
    assert '1' in cache_file(tmp_path)['searches']


def test_fill_401_and_failures(tmp_path):
    fake = FakeTmdb(status=401)
    data, findings = fill(tmp_path, [have(i, tmdb_show=100 + i) for i in range(5)], fake)
    assert len(fake.calls) == 1 and any('401' in f.message and f.attention for f in findings)
    assert not any(f.blocking for f in findings)
    fake = FakeTmdb(status=500)
    _, findings = fill(tmp_path / 'b', [have(i, tmdb_show=100 + i) for i in range(1, 20)], fake)
    assert len(fake.calls) == 5 and any('in a row' in f.message for f in findings)
    assert cache_file(tmp_path / 'b')['external_ids'] == {}


def test_fill_429_retry_after(tmp_path):
    state = {'n': 0}
    inner = FakeTmdb(external=EXTERNAL)
    sleeps = []

    def flaky(path, params, api_key):
        state['n'] += 1
        return Response(429, {'retry-after': '4'}, None) if state['n'] == 1 else inner(path, params, api_key)

    data, _ = fill_external_ids([have(1, tmdb_show=100)], KEY, tmp_path / 'c.json', TODAY,
                                get=flaky, sleep=sleeps.append)
    assert 4 in sleeps and data.records[1].ids['imdb'] == 'tt1234567'


def test_fill_key_never_leaks(tmp_path):
    def exploding(path, params, api_key):
        raise RuntimeError(f'{path}?api_key={api_key}')

    data, findings = fill(tmp_path, [have(i, tmdb_show=i) for i in range(1, 8)], exploding)
    assert KEY not in json.dumps([f.message for f in findings])
    assert KEY not in (tmp_path / 'cache.json').read_text()
    ok = FakeTmdb(external=EXTERNAL)
    _, findings = fill(tmp_path / 'ok', [have(1, tmdb_show=100)], ok)
    assert KEY not in json.dumps([f.message for f in findings])
    assert KEY not in (tmp_path / 'ok' / 'cache.json').read_text()


# Junk from TMDB never reaches the merge

JUNK_EXTERNAL = {'/tv/100/external_ids': {'id': 100, 'imdb_id': 'nm0000001', 'tvdb_id': -5},
                 '/tv/101/external_ids': {'id': 101, 'imdb_id': ' tt42 ', 'tvdb_id': True},
                 '/tv/102/external_ids': {'id': 102, 'imdb_id': 'tt7', 'tvdb_id': 3.5}}


def test_junk_from_the_api_is_dropped(tmp_path):
    wanted = [have(i, tmdb_show=i + 99) for i in (1, 2, 3)]
    data, _ = fill(tmp_path, wanted, FakeTmdb(external=JUNK_EXTERNAL))
    assert 1 not in data.records and data.records[2].ids == {'imdb': 'tt42'} and data.records[3].ids == {'imdb': 'tt7'}
    assert cache_file(tmp_path)['external_ids']['tv:100']['ids'] == {}


def test_junk_candidate_ids_are_ignored(tmp_path):
    fake = FakeTmdb(tv={'Frieren': [show('abc', 'Frieren', 2026), show(True, 'Frieren', 2026), show(-1, 'Frieren', 2026)]})
    result, _ = run(tmp_path, [rec(1, 'Frieren')], fake)
    assert result[0] is None or 1 not in result[0].records


def test_junk_in_the_cache_file_is_dropped(tmp_path):
    cache = {'searches': {'1': {'title': 'Frieren', 'year': 2026, 'media_type': 'TV', 'checked': TODAY.isoformat(),
                                'ids': {'tmdb_show': 100, 'imdb': 'garbage', 'tvdb': -1}},
                          '2': {'title': 'Other', 'year': 2026, 'media_type': 'TV', 'checked': TODAY.isoformat(),
                                'ids': {'tmdb_show': 'x', 'imdb': 'tt5'}}},
             'external_ids': {'tv:100': {'checked': TODAY.isoformat(), 'ids': {'imdb': 'tt1', 'tvdb': 'junk', 'other': 5}},
                              'tv:101': 'not a dict'}}
    (tmp_path / 'cache.json').write_text(json.dumps(cache))
    result, _ = run(tmp_path, [rec(1, 'Frieren'), rec(2, 'Other')], FakeTmdb(), key=None)
    assert ids_of(result, 1) == {'tmdb_show': 100} and 2 not in result[0].records
    data, _ = fill(tmp_path, [have(1, tmdb_show=100), have(2, tmdb_show=101)], FakeTmdb(), key=None)
    assert data.records[1].ids == {'imdb': 'tt1'} and 2 not in data.records


# Search budget

def test_search_only_for_active_or_recent_shows(tmp_path):
    fake = FakeTmdb()
    wanted = [rec(1, 'Old', year=2019, status='FINISHED'), rec(2, 'Edge', year=2023, status='FINISHED'),
              rec(3, 'Too old', year=2022, status='FINISHED'), rec(4, 'Airing old', year=2010, status='ONGOING'),
              rec(5, 'No year', year=None, status='FINISHED'), rec(6, 'Soon', year=None, status='UPCOMING')]
    run(tmp_path, wanted, fake)
    assert sorted(c[1]['query'] for c in fake.searches()) == ['Airing old', 'Edge', 'Soon']


def test_cached_matches_of_old_shows_are_still_returned(tmp_path):
    ok = FakeTmdb(tv={'Frieren': [show(100, 'Frieren', 2026)]}, external=EXTERNAL)
    run(tmp_path, [rec(1, 'Frieren', status='ONGOING')], ok)
    (result, _), _ = run(tmp_path, [rec(1, 'Frieren', status='ONGOING')], FakeTmdb(), key=None,
                         today=TODAY + timedelta(days=1000))
    assert ids_of(result, 1)['tmdb_show'] == 100


def test_order_never_searched_before_oldest_check(tmp_path):
    shows = [rec(1, 'A', status='FINISHED'), rec(2, 'B', status='FINISHED'), rec(3, 'C', status='FINISHED')]
    run(tmp_path, shows[:2], FakeTmdb(), max_lookups=1)  # only 2 (newest id) is searched
    run(tmp_path, shows[:1], FakeTmdb(), today=TODAY + timedelta(days=30))
    fake = FakeTmdb()
    run(tmp_path, shows, fake, today=TODAY + timedelta(days=100), max_lookups=3)
    assert [c[1]['query'] for c in fake.searches()] == ['C', 'B', 'A']  # never searched, then oldest


def test_every_eligible_show_gets_a_turn(tmp_path):
    shows = [rec(i, f'Show {i}', year=2025 - i % 3, status=('ONGOING' if i % 10 == 0 else 'FINISHED'))
             for i in range(1, 351)]
    first = day = date(2026, 6, 1)
    seen = {}
    for _ in range(12):
        fake = FakeTmdb()
        run(tmp_path, shows, fake, today=day, max_lookups=100)
        for call in fake.searches():
            seen.setdefault(call[1]['query'], day)
        day += timedelta(days=1)
    assert len(seen) == 350  # 100 a day, nobody is starved by the ones before them
    # the airing ones went first
    assert all((seen[f'Show {i}'] - first).days == 0 for i in range(10, 351, 10)[:30])


def test_every_show_gets_its_external_ids_look_in_turn(tmp_path):
    wanted = [have(i, status='FINISHED', tmdb_show=1000 + i) for i in range(1, 301)]
    seen, day = set(), TODAY
    for _ in range(4):
        fake = FakeTmdb()
        fill(tmp_path, wanted, fake, today=day, max_lookups=100)
        seen |= {c[0] for c in fake.calls}
        day += timedelta(days=1)
    assert len(seen) == 300


def cache_file(tmp_path):
    return json.loads((tmp_path / 'cache.json').read_text())
