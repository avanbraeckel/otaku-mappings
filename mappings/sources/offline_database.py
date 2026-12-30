"""anime-offline-database (minified): one entry per anime, IDs hidden in the `sources` URLs."""
import re

from mappings.model import MEDIA_TYPES, STATUSES, SourceData
from mappings.sources._common import RecordBuilder, expect, load_json, positive_int

NAME = 'offline_database'

SOURCE_PATTERNS = {
    'mal': re.compile(r'^https?://myanimelist\.net/anime/(\d+)/?$'),
    'anilist': re.compile(r'^https?://anilist\.co/anime/(\d+)/?$'),
    'kitsu': re.compile(r'^https?://kitsu\.(?:app|io)/anime/(\d+)/?$'),
    'anidb': re.compile(r'^https?://anidb\.net/anime/(\d+)/?$'),
    'simkl': re.compile(r'^https?://simkl\.com/anime/(\d+)/?$'),
}
MAL_PICTURE_PREFIX = 'https://cdn.myanimelist.net/images/anime/'
PICTURE_PATH = re.compile(r'[\w.\-]+(/[\w.\-]+)+')  # same shape the gate accepts
SECONDS_PER_UNIT = {'SECONDS': 1, 'MINUTES': 60, 'HOURS': 3600}


def parse(raw: bytes) -> SourceData:
    document = expect(load_json(raw), dict, 'offline_database top level')
    entries = expect(document.get('data'), list, 'offline_database data')
    builder = RecordBuilder(NAME)
    for entry in entries:
        if isinstance(entry, dict):
            add_entry(builder, entry)
    last_update = document.get('lastUpdate')
    return builder.build(last_update if isinstance(last_update, str) else None)


def extract_ids(sources) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {key: [] for key in SOURCE_PATTERNS}
    for url in sources if isinstance(sources, list) else []:
        if not isinstance(url, str):
            continue
        for key, pattern in SOURCE_PATTERNS.items():
            match = pattern.match(url)
            if match and positive_int(match[1]) not in found[key]:
                found[key].append(positive_int(match[1]))
    return found


def add_entry(builder: RecordBuilder, entry: dict) -> None:
    found = extract_ids(entry.get('sources'))
    mal_ids = sorted(found.pop('mal'))
    if not mal_ids:
        return
    fields = entry_fields(entry)
    if len(mal_ids) > 1:
        # facts of one merged entry may fit only one of its MAL IDs
        for key in ('picture', 'episodes', 'score', 'duration'):
            fields.pop(key)
    for index, mal_id in enumerate(mal_ids):
        builder.add(mal_id, ids_for(found, len(mal_ids), index), **fields)


def ids_for(found: dict[str, list[int]], mal_count: int, index: int) -> dict:
    """Another site's ID goes to a MAL ID only when the counts match, paired in ascending order."""
    if mal_count == 1:
        return {key: values[0] for key, values in found.items() if len(values) == 1}
    return {key: sorted(values)[index] for key, values in found.items() if len(values) == mal_count}


def entry_fields(entry: dict) -> dict:
    title = entry.get('title')
    synonyms = entry.get('synonyms')
    return {
        'title': title if isinstance(title, str) else None,
        'synonyms': tuple(s for s in synonyms if isinstance(s, str)) if isinstance(synonyms, list) else (),
        'picture': picture_path(entry.get('picture')),
        'media_type': entry.get('type') if entry.get('type') in MEDIA_TYPES else None,
        'status': entry.get('status') if entry.get('status') in STATUSES else None,
        'year': year_of(entry.get('animeSeason')),
        'episodes': positive_int(entry.get('episodes')),  # 0 means unknown
        'duration': duration_seconds(entry.get('duration')),
        'score': median_score(entry.get('score')),
    }


def picture_path(url) -> str | None:
    if not isinstance(url, str) or not url.startswith(MAL_PICTURE_PREFIX):
        return None
    path = url[len(MAL_PICTURE_PREFIX):]
    return path if PICTURE_PATH.fullmatch(path) and '//' not in path else None


def year_of(season) -> int | None:
    return positive_int(season.get('year')) if isinstance(season, dict) else None


def duration_seconds(duration) -> int | None:
    if not isinstance(duration, dict):
        return None
    value, factor = duration.get('value'), SECONDS_PER_UNIT.get(duration.get('unit'))
    if isinstance(value, (int, float)) and not isinstance(value, bool) and factor and value > 0:
        return round(value * factor)
    return None


def median_score(score) -> float | None:
    median = score.get('median') if isinstance(score, dict) else None
    if isinstance(median, (int, float)) and not isinstance(median, bool) and median > 0:
        return round(median, 2)
    return None
