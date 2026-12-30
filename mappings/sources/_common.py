"""Helpers shared by the source readers."""
import json
import os
import re
import tempfile
from pathlib import Path

from mappings.model import Record, SourceData

IMDB_PATTERN = re.compile(r'tt\d+')


def positive_int(value) -> int | None:
    """An ID as a positive int, or None for anything else (bools, floats, junk)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        return positive_int(int(value.strip()))
    return None


def imdb_id(value) -> str | None:
    if isinstance(value, str) and IMDB_PATTERN.fullmatch(value.strip()):
        return value.strip()
    return None


def write_atomically(path: Path, data: bytes) -> None:
    """Write next to the target and rename, so a crash never leaves a half file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as temp:
            temp.write(data)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def only_one(values):
    """The single distinct value, or None when there are none or several."""
    distinct = list(dict.fromkeys(v for v in values if v is not None))
    return distinct[0] if len(distinct) == 1 else None


def load_json(raw: bytes):
    try:
        return json.loads(raw)
    except (ValueError, RecursionError) as error:  # UnicodeDecodeError is a ValueError
        raise ValueError(f'not valid JSON: {error}') from error


def expect(value, kind: type, what: str):
    if not isinstance(value, kind):
        raise ValueError(f'{what} should be {kind.__name__}, got {type(value).__name__}')
    return value


class RecordBuilder:
    """Collects entries per MAL ID.

    When two entries disagree about an ID of the same MAL ID, that ID is dropped for it:
    a missing ID is better than a wrong one. Other fields keep the first value.
    """

    def __init__(self, name: str):
        self.name = name
        self.records: dict[int, Record] = {}
        self._conflicts: dict[int, set[str]] = {}

    def add(self, mal_id: int, ids: dict | None = None, **fields) -> Record:
        record = self.records.setdefault(mal_id, Record(mal_id=mal_id))
        for key, value in (ids or {}).items():
            self._add_id(record, key, value)
        for key, value in fields.items():
            if value is None or value == () or value == '':
                continue
            current = getattr(record, key)
            if current is None or current is False or current == ():
                setattr(record, key, value)
        return record

    def _add_id(self, record: Record, key: str, value) -> None:
        conflicts = self._conflicts.setdefault(record.mal_id, set())
        if value is None or key in conflicts:
            return
        if key not in record.ids:
            record.ids[key] = value
        elif record.ids[key] != value:
            del record.ids[key]
            conflicts.add(key)

    def build(self, as_of: str | None) -> SourceData:
        return SourceData(self.name, as_of, self.records)
