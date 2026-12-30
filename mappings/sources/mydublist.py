"""Joelis57/MyDubList: the MAL IDs that have an English dub."""
from mappings.model import SourceData
from mappings.sources._common import RecordBuilder, expect, load_json, positive_int

NAME = 'mydublist'


def parse(raw: bytes) -> SourceData:
    document = expect(load_json(raw), dict, 'mydublist top level')
    dubbed = expect(document.get('dubbed'), list, 'mydublist dubbed')
    builder = RecordBuilder(NAME)
    for value in dubbed:
        mal_id = positive_int(value)
        if mal_id:
            builder.add(mal_id, dubbed=True)
    return builder.build(None)
