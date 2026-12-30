"""nattadasu/animeApi: one TSV row per anime, with the MAL ID in `myanimelist`."""
import csv
import io

from mappings.sources._common import RecordBuilder, imdb_id, positive_int
from mappings.model import SourceData

NAME = 'animeapi'

# Plain columns; TMDB and Trakt need their type column and are handled apart.
SIMPLE_IDS = {'anilist': 'anilist', 'kitsu': 'kitsu', 'anidb': 'anidb', 'simkl': 'simkl', 'thetvdb': 'tvdb'}
TMDB_KEYS = {'tv': 'tmdb_show', 'movie': 'tmdb_movie'}


def parse(raw: bytes) -> SourceData:
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError as error:
        raise ValueError(f'not UTF-8: {error}') from error
    reader = csv.DictReader(io.StringIO(text, newline=''), delimiter='\t')
    if not reader.fieldnames or 'myanimelist' not in reader.fieldnames:
        raise ValueError('animeapi: no myanimelist column')
    builder = RecordBuilder(NAME)
    for row in reader:
        mal_id = positive_int(row.get('myanimelist'))
        if mal_id:
            builder.add(mal_id, row_ids(row), title=(row.get('title') or '').strip() or None)
    return builder.build(None)


def row_ids(row: dict) -> dict:
    ids = {key: positive_int(row.get(column)) for column, key in SIMPLE_IDS.items()}
    ids['imdb'] = imdb_id(row.get('imdb'))
    # tv and movie IDs are separate number spaces, so no type means no ID
    tmdb_key = TMDB_KEYS.get((row.get('themoviedb_type') or '').strip())
    if tmdb_key:
        ids[tmdb_key] = positive_int(row.get('themoviedb'))
    if (row.get('trakt_may_invalid') or '').strip().lower() != 'true':
        ids['trakt'] = positive_int(row.get('trakt'))
    return {key: value for key, value in ids.items() if value is not None}
