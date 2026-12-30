"""Wikidata (CC0) through a SPARQL endpoint: one row per MAL ID with the IDs other databases linked to it.

config/sources.json holds this QUERY, URL-encoded, as a plain GET URL.
"""
from mappings.model import SourceData
from mappings.sources._common import RecordBuilder, expect, imdb_id, load_json, positive_int

NAME = 'wikidata'

QUERY = '''PREFIX wdt: <http://www.wikidata.org/prop/direct/>
SELECT ?i ?mal ?imdb ?tvdb ?tv ?movie ?al ?kitsu ?anidb WHERE {
  ?i wdt:P4086 ?mal .
  OPTIONAL { ?i wdt:P345 ?imdb }
  OPTIONAL { ?i wdt:P4835 ?tvdb }
  OPTIONAL { ?i wdt:P4983 ?tv }
  OPTIONAL { ?i wdt:P4947 ?movie }
  OPTIONAL { ?i wdt:P8729 ?al }
  OPTIONAL { ?i wdt:P11495 ?kitsu }
  OPTIONAL { ?i wdt:P5646 ?anidb }
}'''

# result variable -> key in Record.ids
VARIABLES = {'tvdb': 'tvdb', 'tv': 'tmdb_show', 'movie': 'tmdb_movie', 'al': 'anilist', 'kitsu': 'kitsu', 'anidb': 'anidb'}


def parse(raw: bytes) -> SourceData:
    document = expect(load_json(raw), dict, 'wikidata top level')
    results = expect(document.get('results'), dict, 'wikidata results')
    rows = [row for row in expect(results.get('bindings'), list, 'wikidata bindings') if isinstance(row, dict)]
    mal_by_item = mal_ids_by_item(rows)
    values = collect_values(rows, mal_by_item)
    builder = RecordBuilder(NAME)
    for mal_id, found in values.items():
        builder.add(mal_id, {key: only_value(candidates) for key, candidates in found.items()})
    return builder.build(None)


def cell(row: dict, name: str) -> str | None:
    value = row.get(name)
    text = value.get('value') if isinstance(value, dict) else None
    return text.strip() if isinstance(text, str) else None


def mal_ids_by_item(rows: list[dict]) -> dict[str, set[int]]:
    found: dict[str, set[int]] = {}
    for row in rows:
        item, mal_id = cell(row, 'i'), positive_int(cell(row, 'mal'))
        if item and mal_id:
            found.setdefault(item, set()).add(mal_id)
    return found


def collect_values(rows: list[dict], mal_by_item: dict[str, set[int]]) -> dict[int, dict[str, set]]:
    values: dict[int, dict[str, set]] = {}
    for row in rows:
        mals = mal_by_item.get(cell(row, 'i') or '', set())
        if len(mals) != 1:
            continue  # one item for a whole franchise: its IDs fit no single MAL ID
        found = values.setdefault(next(iter(mals)), {})
        for variable, key in VARIABLES.items():
            if positive_int(cell(row, variable)):
                found.setdefault(key, set()).add(positive_int(cell(row, variable)))
        if imdb_id(cell(row, 'imdb')):
            found.setdefault('imdb', set()).add(imdb_id(cell(row, 'imdb')))
    return values


def only_value(candidates: set):
    """Several values for one ID key are ambiguous, so none is kept."""
    return next(iter(candidates)) if len(candidates) == 1 else None
