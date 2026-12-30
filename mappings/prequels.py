"""New seasons often lack TMDB, TVDB and IMDb IDs that the earlier season already has.

Those three are show-level IDs, so a TV or ONA sequel can take them from its prequel,
as long as the match is unambiguous.
"""
from collections import defaultdict
from datetime import date

from mappings.model import Record, Row, SourceData
from mappings.titles import normalise, strip_season_marker

SHOW_TYPES = ('TV', 'ONA')
RECENT_YEARS = 3
# column in the published table -> ID key in a Record
COPIED = (('themoviedb_id', 'tmdb_show'), ('thetvdb_id', 'tvdb'), ('imdb_id', 'imdb'))


def is_show(row: Row) -> bool:
    return row.values.get('anime_media_type') in SHOW_TYPES


def titles_of(mal_id: int, row: Row, offline: dict[int, Record]) -> list[str]:
    record = offline.get(mal_id)
    titles = [row.values.get('mal_title'), *(record.synonyms if record else ())]
    return [t for t in titles if t]


def year_of(mal_id: int, offline: dict[int, Record]) -> int | None:
    record = offline.get(mal_id)
    return record.year if record else None


def wants_ids(row: Row, year: int | None, today: date, max_age_years: int | None) -> bool:
    if row.values.get('status') in ('ONGOING', 'UPCOMING'):
        return True
    return max_age_years is None or (year is not None and year >= today.year - max_age_years)


def missing_columns(row: Row) -> list[str]:
    return [col for col, _ in COPIED if row.values.get(col) in (None, '')]


def title_index(rows: dict[int, Row], offline: dict[int, Record]) -> dict[str, set[int]]:
    """Normalised title -> TV/ONA MAL IDs. A title with a season marker is also filed without it."""
    index: dict[str, set[int]] = defaultdict(set)
    for mal_id, row in rows.items():
        if not is_show(row):
            continue
        for title in titles_of(mal_id, row, offline):
            index[normalise(title)].add(mal_id)
            base = strip_season_marker(title, allow_first=True)
            if base:
                index[normalise(base)].add(mal_id)
    return index


def earlier_seasons(mal_id: int, rows: dict[int, Row], offline: dict[int, Record],
                    index: dict[str, set[int]]) -> list[int]:
    """Older TV/ONA rows whose title equals ours with the season marker removed."""
    year = year_of(mal_id, offline)
    found: set[int] = set()
    row = rows[mal_id]
    # Only our own main title: a synonym like 'X Season 2' can come from an older, different show
    for title in titles_of(mal_id, row, offline)[:1]:
        base = strip_season_marker(title)
        if base:
            found |= index.get(normalise(base), set())
    found.discard(mal_id)
    older = []
    for other in found:
        other_year = year_of(other, offline)
        if year is not None and other_year is not None and (other_year, other) < (year, mal_id):
            older.append(other)
    return sorted(older)


def agreed_ids(prequels: list[Row]) -> dict[str, int | str]:
    """ID key -> value, for each ID every prequel with a show-type TMDB ID agrees on."""
    shows = [r for r in prequels if r.values.get('global_media_type') == 'show' and r.values.get('themoviedb_id')]
    if len({r.values['themoviedb_id'] for r in shows}) != 1:
        return {}  # nothing, or two different shows share the title
    agreed = {}
    for col, key in COPIED:
        values = {r.values[col] for r in shows if r.values.get(col) not in (None, '')}
        labels = [v for v in values if isinstance(v, str) and key != 'imdb']
        if len(values) == 1 and not labels:
            agreed[key] = next(iter(values))
    return agreed


def inherit_for(mal_id: int, rows: dict[int, Row], offline: dict[int, Record],
                index: dict[str, set[int]]) -> dict[str, int | str]:
    row = rows[mal_id]
    prequels = earlier_seasons(mal_id, rows, offline, index)
    agreed = agreed_ids([rows[p] for p in prequels])
    own_tmdb = row.values.get('themoviedb_id')
    if own_tmdb and agreed.get('tmdb_show') != own_tmdb:
        return {}  # it already knows a different show, so the title match is suspect
    return {key: agreed[key] for col, key in COPIED if col in missing_columns(row) and key in agreed}


def inherit_show_ids(rows: dict[int, Row], sources: dict[str, SourceData],
                     today: date | None = None, max_age_years: int | None = RECENT_YEARS,
                     ) -> SourceData | None:
    """Records with the missing tmdb_show, tvdb and imdb IDs taken from the prequel."""
    today = today or date.today()
    offline = sources['offline_database'].records if 'offline_database' in sources else {}
    index = title_index(rows, offline)
    records = {}
    for mal_id, row in rows.items():
        if not is_show(row) or not missing_columns(row):
            continue
        if not wants_ids(row, year_of(mal_id, offline), today, max_age_years):
            continue
        ids = inherit_for(mal_id, rows, offline, index)
        if ids:
            records[mal_id] = Record(mal_id=mal_id, ids=ids)
    if not records:
        return None
    return SourceData('prequel', today.isoformat(), records)
