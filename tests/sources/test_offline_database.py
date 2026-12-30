import json

import pytest

from mappings.sources import offline_database


def make(*entries, last_update='2026-12-13') -> bytes:
    return json.dumps({'lastUpdate': last_update, 'data': list(entries)}).encode()


def entry(sources, **extra):
    return {'sources': sources, 'title': 'T', 'type': 'TV', 'status': 'FINISHED', 'episodes': 12, **extra}


FULL = entry(
    ['https://myanimelist.net/anime/51478', 'https://anilist.co/anime/142051', 'https://kitsu.app/anime/47450',
     'https://anidb.net/anime/1', 'https://simkl.com/anime/9', 'https://anime-planet.com/anime/foo-5'],
    synonyms=['Alt'], animeSeason={'season': 'FALL', 'year': 2020}, duration={'value': 24 * 60, 'unit': 'SECONDS'},
    score={'median': 6.123999999999999}, picture='https://cdn.myanimelist.net/images/anime/1615/149911.jpg')


def test_reads_everything_from_a_full_entry():
    data = offline_database.parse(make(FULL))
    record = data.records[51478]
    assert data.as_of == '2026-12-13'
    assert record.ids == {'anilist': 142051, 'kitsu': 47450, 'anidb': 1, 'simkl': 9}
    assert (record.title, record.synonyms, record.media_type, record.status) == ('T', ('Alt',), 'TV', 'FINISHED')
    assert (record.year, record.episodes, record.duration, record.score) == (2020, 12, 1440, 6.12)
    assert record.picture == '1615/149911.jpg'


def test_kitsu_io_and_missing_fields():
    record = offline_database.parse(make(entry(['https://myanimelist.net/anime/5', 'https://kitsu.io/anime/7'],
                                                episodes=0, animeSeason={'season': 'FALL'}))).records[5]
    assert record.ids == {'kitsu': 7}
    assert (record.episodes, record.year, record.duration, record.score, record.picture) == (None, None, None, None, None)


def test_minutes_convert_and_foreign_pictures_are_dropped():
    record = offline_database.parse(make(entry(['https://myanimelist.net/anime/5'], duration={'value': 24, 'unit': 'MINUTES'},
                                                picture='https://cdn.anime-planet.com/x.jpg'))).records[5]
    assert record.duration == 1440 and record.picture is None


def test_entries_without_mal_and_bad_entries_are_skipped():
    raw = make(entry(['https://anilist.co/anime/1']), 'junk', {'sources': 5}, entry(['https://myanimelist.net/anime/abc']),
               entry(['https://myanimelist.net/anime/3'], type='NOPE', status=None, score='x', duration=3))
    records = offline_database.parse(raw).records
    assert list(records) == [3]
    assert records[3].media_type is None and records[3].status is None


def test_several_mal_ids_pair_other_ids_only_when_counts_match():
    matching = entry(['https://myanimelist.net/anime/10', 'https://myanimelist.net/anime/11',
                      'https://anilist.co/anime/10', 'https://anilist.co/anime/11',
                      'https://kitsu.app/anime/50'],
                     picture='https://cdn.myanimelist.net/images/anime/1/2.jpg', episodes=11, score={'median': 7})
    records = offline_database.parse(make(matching)).records
    assert records[10].ids == {'anilist': 10} and records[11].ids == {'anilist': 11}
    assert records[10].title == 'T' and records[10].media_type == 'TV'
    assert (records[10].picture, records[10].episodes, records[10].score) == (None, None, None)


def test_one_other_id_for_two_mal_ids_goes_to_neither():
    raw = make(entry(['https://myanimelist.net/anime/315', 'https://myanimelist.net/anime/60451', 'https://anilist.co/anime/315']))
    records = offline_database.parse(raw).records
    assert records[315].ids == records[60451].ids == {}


def test_wrong_shape_raises():
    for raw in (b'[]', b'{"data": {}}', b'{}', b'nope'):
        with pytest.raises(ValueError):
            offline_database.parse(raw)


def test_picture_paths_the_gate_would_reject_are_dropped():
    prefix = 'https://cdn.myanimelist.net/images/anime/'
    for bad in ('', 'x.jpg', '1//2.jpg', '1/ 2.jpg', '1/2?x=1.jpg'):
        record = offline_database.parse(make(entry(['https://myanimelist.net/anime/5'], picture=prefix + bad))).records[5]
        assert record.picture is None, bad
