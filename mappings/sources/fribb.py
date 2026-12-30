"""Fribb/anime-lists, anime-list-full.json: a list of entries keyed by MAL ID."""
from mappings.model import MEDIA_TYPES, SourceData
from mappings.sources._common import RecordBuilder, expect, imdb_id, load_json, only_one, positive_int

NAME = 'fribb'
SIMPLE_IDS = {'anilist_id': 'anilist', 'kitsu_id': 'kitsu', 'anidb_id': 'anidb', 'simkl_id': 'simkl', 'tvdb_id': 'tvdb'}
# Anything with a fixed single owner. Several MAL IDs in one entry cannot all have these.
SHARED_KEYS = ('tvdb', 'tmdb_show', 'tmdb_movie', 'imdb')


def parse(raw: bytes) -> SourceData:
    entries = expect(load_json(raw), list, 'fribb top level')
    builder = RecordBuilder(NAME)
    for entry in entries:
        if isinstance(entry, dict):
            add_entry(builder, entry)
    return builder.build(None)


def as_list(value) -> list:
    return value if isinstance(value, list) else [value]


def add_entry(builder: RecordBuilder, entry: dict) -> None:
    mal_ids = [m for m in map(positive_int, as_list(entry.get('mal_id'))) if m]
    if not mal_ids:
        return
    ids = entry_ids(entry)
    if len(mal_ids) > 1:
        # one AniList/Kitsu/AniDB/Simkl ID cannot belong to several MAL IDs
        ids = {key: value for key, value in ids.items() if key in SHARED_KEYS}
    media_type = entry.get('type') if entry.get('type') in MEDIA_TYPES else None
    season = entry.get('season')
    tvdb_season = season.get('tvdb') if isinstance(season, dict) else None
    tvdb_season = tvdb_season if isinstance(tvdb_season, int) and not isinstance(tvdb_season, bool) and tvdb_season >= 0 else None
    for mal_id in mal_ids:
        builder.add(mal_id, ids, media_type=media_type, tvdb_season=tvdb_season)


def entry_ids(entry: dict) -> dict:
    ids = {key: positive_int(entry.get(column)) for column, key in SIMPLE_IDS.items()}
    ids['imdb'] = only_one(imdb_id(v) for v in as_list(entry.get('imdb_id')))
    ids.update(tmdb_ids(entry.get('themoviedb_id')))
    return {key: value for key, value in ids.items() if value is not None}


def tmdb_ids(value) -> dict:
    """{"tv": 123} or {"movie": [1, 2]}. Several movies is ambiguous, so none is kept."""
    if not isinstance(value, dict):
        return {}
    found = {}
    shows = [positive_int(v) for v in as_list(value.get('tv'))]
    movies = [positive_int(v) for v in as_list(value.get('movie'))]
    found['tmdb_show'] = only_one(shows)
    found['tmdb_movie'] = only_one(movies)
    return found
