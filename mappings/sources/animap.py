"""cplieger/animap: `entries` (AniList + MAL + AniDB IDs) and `anime` rows (AniDB -> TVDB)."""
from mappings.model import SourceData
from mappings.sources._common import RecordBuilder, expect, load_json, only_one, positive_int

NAME = 'animap'
# Version 3 only adds members this reader does not use.
SUPPORTED_VERSIONS = (2, 3)


def parse(raw: bytes) -> SourceData:
    document = expect(load_json(raw), dict, 'animap top level')
    if document.get('version') not in SUPPORTED_VERSIONS:
        raise ValueError(f"animap version {document.get('version')!r} is not supported")
    entries = expect(document.get('entries'), list, 'animap entries')
    tvdb_by_anidb = tvdb_ids(expect(document.get('anime'), list, 'animap anime'))
    builder = RecordBuilder(NAME)
    for entry in entries:
        if isinstance(entry, dict):
            add_entry(builder, entry, tvdb_by_anidb)
    generated_at = document.get('generated_at')
    return builder.build(generated_at[:10] if isinstance(generated_at, str) else None)


def tvdb_ids(rows: list) -> dict[int, int]:
    found = {}
    for row in rows:
        if isinstance(row, dict) and positive_int(row.get('anidb_id')) and positive_int(row.get('tvdb_id')):
            found[positive_int(row['anidb_id'])] = positive_int(row['tvdb_id'])
    return found


def id_list(value) -> list[int]:
    if not isinstance(value, list):
        return []
    return [i for i in map(positive_int, value) if i]


def add_entry(builder: RecordBuilder, entry: dict, tvdb_by_anidb: dict[int, int]) -> None:
    ids = entry.get('ids') if isinstance(entry.get('ids'), dict) else {}
    mal_ids = id_list(ids.get('mal'))
    if len(mal_ids) != 1:
        return  # one AniList ID for several MAL IDs cannot be split safely
    anidb_ids = id_list(ids.get('anidb'))
    anidb = anidb_ids[0] if len(anidb_ids) == 1 else None  # several AniDB entries: which one is it?
    builder.add(mal_ids[0], {
        'anilist': positive_int(entry.get('anilist_id')),
        'anidb': anidb,
        # parts of one show share a TVDB series, so that one is safe even without a single AniDB ID
        'tvdb': only_one(tvdb_by_anidb.get(a) for a in anidb_ids) if all(a in tvdb_by_anidb for a in anidb_ids) else None,
    })
