"""One reader per source. READERS is keyed like config/sources.json."""
from collections.abc import Callable

from mappings.model import SourceData
from mappings.sources import animap, animeapi, anibridge, fribb, mydublist, offline_database, wikidata

READERS: dict[str, Callable[[bytes], SourceData]] = {
    'animeapi': animeapi.parse,
    'fribb': fribb.parse,
    'offline_database': offline_database.parse,
    'animap': animap.parse,
    'anibridge': anibridge.parse,
    'mydublist': mydublist.parse,
    'wikidata': wikidata.parse,
}
