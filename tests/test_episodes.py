from mappings.episodes import episode_columns, format_range, pick_range
from mappings.model import EpisodeRange


def tvdb(season, start, end, target_start, target_end, series=10):
    return EpisodeRange('tvdb', series, season, start, end, target_start, target_end)


def test_format_range():
    assert format_range(1, 12) == '1 - 12'


def test_pick_range_needs_matching_series_and_season():
    ranges = [tvdb(1, 1, 12, 1, 12), tvdb(2, 1, 12, 1, 12), tvdb(1, 1, 5, 1, 5, series=99)]
    assert pick_range(ranges, 10, 2).season == 2
    assert pick_range(ranges, 10, 3) is None
    assert pick_range(ranges, None, 1) is None
    assert pick_range([EpisodeRange('tmdb_show', 10, 1, 1, 2, 1, 2)], 10, 1) is None


def test_pick_range_prefers_widest_then_real_season_without_season():
    ranges = [tvdb(0, 1, 30, 1, 30), tvdb(1, 1, 12, 1, 12), tvdb(2, 1, 6, 1, 6)]
    assert pick_range(ranges, 10).season == 1
    assert pick_range([tvdb(0, 1, 3, 1, 3)], 10).season == 0
    assert pick_range([tvdb(1, 1, 6, 1, 6), tvdb(1, 7, 20, 9, 22)], 10, 1).end == 20


def test_split_season_range():
    assert episode_columns(tvdb(1, 1, 12, 15, 26), 12) == ('1 - 12', '15 - 26')


def test_open_end_uses_known_count_or_nothing():
    rng = tvdb(1, 1, None, 15, None)
    assert episode_columns(rng, 12) == ('1 - 12', '15 - 26')
    assert episode_columns(rng, None) == (None, None)
    assert episode_columns(tvdb(1, 5, None, 5, None), 3) == (None, None)


def test_no_range_uses_episode_count():
    assert episode_columns(None, 24) == ('1 - 24', '1 - 24')
    assert episode_columns(None, None) == (None, None)
    assert episode_columns(None, 0) == (None, None)


def test_absolute_ignores_ranges():
    assert episode_columns(tvdb(1, 1, 12, 15, 26), 500, absolute=True) == ('1 - 500', '1 - 500')


def test_specials_season_keeps_plain_numbers():
    assert episode_columns(tvdb(0, 1, 1, 3, 3), 1) == ('1 - 1', '1 - 1')
