"""Find TMDB IDs by title for airing and upcoming shows the open sources have not mapped yet.

A missing ID is much better than a wrong one, so every rule here errs towards no match.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from mappings.model import Finding, Record, SourceData
from mappings.sources._common import imdb_id, positive_int, write_atomically
from mappings.titles import normalise, strip_season_marker

API_BASE = 'https://api.themoviedb.org/3'
SEARCHABLE_TYPES = ('TV', 'ONA', 'MOVIE')
ANIMATION_GENRE = 16
MATCH_RECHECK_DAYS = 180
MISS_RETRY_DAYS_ACTIVE = 7
MISS_RETRY_DAYS_OTHER = 60
MAX_FAILURES_IN_ROW = 5
MAX_RETRIES_ON_429 = 2
MAX_RETRY_AFTER = 120
MAX_QUERIES_PER_SHOW = 3
REQUEST_DELAY = 0.1
MAX_SEQUEL_GAP_YEARS = 20
RECENT_YEARS = 3  # unknown, finished shows older than this are not searched for

ROMAN = {'ii', 'iii', 'iv', 'v', 'vi', 'vii', 'viii', 'ix', 'x'}

@dataclass
class Response:
    status: int
    headers: dict[str, str]  # lowercase names
    data: object | None


class TmdbError(Exception):
    """A request failed in a way worth counting. The message never holds the URL or the key."""


class _Stop(Exception):
    """End the lookups early. `attention` is for problems the owner has to fix."""

    def __init__(self, message: str, attention: bool = False):
        super().__init__(message)
        self.attention = attention


def default_get(path: str, params: dict[str, str], api_key: str) -> Response:
    query = dict(params)
    headers = {'Accept': 'application/json'}
    if len(api_key) > 40:  # v4 read token
        headers['Authorization'] = f'Bearer {api_key}'
    else:
        query['api_key'] = api_key
    url = f'{API_BASE}{path}?{urllib.parse.urlencode(query)}'
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as resp:
            return Response(resp.status, _lower(resp.headers), json.load(resp))
    except urllib.error.HTTPError as err:
        return Response(err.code, _lower(err.headers), None)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as err:
        # Not chained and not str(err): URLs carry the key
        raise TmdbError(f'request failed ({type(err).__name__})') from None


def _lower(headers) -> dict[str, str]:
    return {k.lower(): v for k, v in headers.items()}


# Titles

def _numbers_and_romans(norm: str) -> tuple[list[str], list[str]]:
    return re.findall(r'\d+', norm), [t for t in norm.split() if t in ROMAN]


def titles_match(a: str, b: str) -> bool:
    """Equal after normalising, or almost equal when it is long enough and has the same numbers."""
    na, nb = normalise(a), normalise(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if min(len(na), len(nb)) < 12 or _numbers_and_romans(na) != _numbers_and_romans(nb):
        return False
    return SequenceMatcher(None, na, nb).ratio() >= 0.94


def exact_match(a: str, b: str) -> bool:
    na = normalise(a)
    return bool(na) and na == normalise(b)


def record_titles(record: Record) -> list[str]:
    seen, titles = set(), []
    for title in (record.title, *record.synonyms):
        if title and normalise(title) not in seen:
            seen.add(normalise(title))
            titles.append(title)
    return titles


def candidate_names(candidate: dict) -> list[str]:
    return [n for n in (candidate.get('name'), candidate.get('original_name'),
                        candidate.get('title'), candidate.get('original_title')) if n]


def candidate_year(candidate: dict) -> int | None:
    text = candidate.get('first_air_date') or candidate.get('release_date') or ''
    return int(text[:4]) if text[:4].isdigit() else None


def is_animation(candidate: dict) -> bool:
    return ANIMATION_GENRE in (candidate.get('genre_ids') or [])


# Matching

def direct_candidates(record: Record, candidates: list[dict]) -> list[dict]:
    """Candidates whose title and year fit. A year that is 1 off needs an exact title."""
    titles = record_titles(record)
    good = []
    for cand in candidates:
        year = candidate_year(cand)
        if record.year is None or year is None or not is_animation(cand):
            continue
        names = candidate_names(cand)
        exact = any(exact_match(t, n) for t in titles for n in names)
        near = exact or any(titles_match(t, n) for t in titles for n in names)
        if (year == record.year and near) or (abs(year - record.year) == 1 and exact):
            good.append(cand)
    return good


def sequel_candidates(record: Record, candidates: list[dict]) -> list[dict]:
    """'X 2nd Season' belongs to TMDB show X, which began in an earlier year."""
    if record.year is None or record.media_type == 'MOVIE':
        return []
    bases = [b for b in (strip_season_marker(t) for t in record_titles(record)) if b]
    good = []
    for cand in candidates:
        year = candidate_year(cand)
        if year is None or not is_animation(cand):
            continue
        if not 0 < record.year - year <= MAX_SEQUEL_GAP_YEARS:
            continue
        if any(exact_match(b, n) for b in bases for n in candidate_names(cand)):
            good.append(cand)
    return good


def pick_match(record: Record, candidates: list[dict]) -> dict | None:
    """The single fitting candidate, or None when there is none or more than one."""
    for finder in (direct_candidates, sequel_candidates):
        found = {c['id']: c for c in finder(record, candidates)}
        if len(found) > 1:
            return None
        if found:
            return next(iter(found.values()))
    return None


# Cache

SECTIONS = ('searches', 'external_ids')
TMDB_ID_KEYS = ('tmdb_show', 'tmdb_movie', 'tvdb')


def load_cache(path: Path) -> dict[str, dict]:
    """The whole file, with one section per function. A flat file from before sections is searches."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not any(isinstance(data.get(name), dict) for name in SECTIONS):
        data = {'searches': data}
    for name in SECTIONS:
        section = data.get(name)
        data[name] = {k: v for k, v in section.items() if isinstance(v, dict)} if isinstance(section, dict) else {}
    return data


def save_cache(path: Path, cache: dict[str, dict]) -> None:
    text = json.dumps(cache, sort_keys=True, indent=1, ensure_ascii=False) + '\n'
    write_atomically(path, text.encode('utf-8'))


def clean_ids(ids) -> dict:
    """Only IDs that pass the same rules as the source readers. Anything else is dropped."""
    if not isinstance(ids, dict):
        return {}
    cleaned = {}
    for key, value in ids.items():
        valid = imdb_id(value) if key == 'imdb' else positive_int(value) if key in TMDB_ID_KEYS else None
        if valid is not None:
            cleaned[key] = valid
    return cleaned


def entry_fits(entry: dict, record: Record) -> bool:
    return (entry.get('title') == record.title and entry.get('year') == record.year
            and entry.get('media_type') == record.media_type)


def entry_age_days(entry: dict, today: date) -> int:
    try:
        return (today - date.fromisoformat(entry['checked'])).days
    except (KeyError, ValueError, TypeError):
        return 10 ** 6


def is_active(record: Record) -> bool:
    return record.status in ('ONGOING', 'UPCOMING')


def entry_is_fresh(entry: dict, record: Record, today: date) -> bool:
    age = entry_age_days(entry, today)
    if entry.get('ids'):
        return age < MATCH_RECHECK_DAYS
    return age < (MISS_RETRY_DAYS_ACTIVE if is_active(record) else MISS_RETRY_DAYS_OTHER)


def make_entry(record: Record, today: date, ids: dict | None) -> dict:
    return {'title': record.title, 'year': record.year, 'media_type': record.media_type,
            'checked': today.isoformat(), 'ids': ids or {}}


# Requests

class Client:
    def __init__(self, get, api_key: str, sleep, max_lookups: int):
        self.get, self.api_key, self.sleep = get, api_key, sleep
        self.left = max_lookups
        self.failures = 0

    def out_of_budget(self) -> bool:
        return self.left <= 0

    def fetch(self, path: str, params: dict[str, str]) -> dict | None:
        """One counted lookup. Returns the JSON, or None for a failure that should not be cached."""
        for attempt in range(MAX_RETRIES_ON_429 + 1):
            self.left -= 1
            resp = self._send(path, params)
            if resp is None:
                break
            if resp.status == 401:
                raise _Stop('TMDB refused the API key (401), so no lookups were made', attention=True)
            if resp.status == 429 and attempt < MAX_RETRIES_ON_429:
                self.sleep(retry_after(resp))
                continue
            if resp.status == 200 and isinstance(resp.data, dict):
                self.failures = 0
                self.sleep(REQUEST_DELAY)
                return resp.data
            break
        self.failures += 1
        if self.failures >= MAX_FAILURES_IN_ROW:
            raise _Stop(f'TMDB failed {MAX_FAILURES_IN_ROW} requests in a row, stopped early')
        return None

    def _send(self, path: str, params: dict[str, str]) -> Response | None:
        try:
            return self.get(path, params, self.api_key)
        except Exception:
            # Nothing from the exception is kept, its message may hold the request URL
            return None


def retry_after(resp: Response) -> float:
    try:
        return min(max(float(resp.headers.get('retry-after', 1)), 0), MAX_RETRY_AFTER)
    except ValueError:
        return 1


def search_queries(record: Record) -> list[str]:
    queries = []
    for title in record_titles(record):
        for q in (strip_season_marker(title), title):
            if q and normalise(q) not in (normalise(x) for x in queries):
                queries.append(q)
    return queries[:MAX_QUERIES_PER_SHOW]


def find_candidates(client: Client, record: Record) -> list[dict] | None:
    kind = 'movie' if record.media_type == 'MOVIE' else 'tv'
    candidates: list[dict] = []
    for query in search_queries(record):
        data = client.fetch(f'/search/{kind}', {'query': query, 'include_adult': 'false'})
        if data is None:
            return None
        for c in data.get('results', []):
            if isinstance(c, dict) and not isinstance(c.get('id'), bool) and isinstance(c.get('id'), int) and c['id'] > 0:
                candidates.append(c)
        if pick_match(record, candidates):
            break
    return candidates


def fetch_external_ids(client: Client, kind: str, tmdb_id: int) -> dict | None:
    """The tvdb (shows only) and imdb IDs TMDB knows, maybe none. None when the request failed."""
    data = client.fetch(f'/{kind}/{tmdb_id}/external_ids', {})
    if data is None:
        return None
    found = {}
    tvdb = positive_int(data.get('tvdb_id')) if kind == 'tv' else None
    if tvdb:
        found['tvdb'] = tvdb
    imdb = imdb_id(data.get('imdb_id'))
    if imdb:
        found['imdb'] = imdb
    return found


def external_ids(client: Client, kind: str, tmdb_id: int) -> dict | None:
    found = fetch_external_ids(client, kind, tmdb_id)
    if found is None:
        return None
    return {'tmdb_movie' if kind == 'movie' else 'tmdb_show': tmdb_id, **found}


def look_up(client: Client, record: Record) -> tuple[bool, dict | None]:
    """(answered, ids). answered is False when a request failed, so nothing should be cached."""
    candidates = find_candidates(client, record)
    if candidates is None:
        return False, None
    match = pick_match(record, candidates)
    if match is None:
        return True, None
    ids = external_ids(client, 'movie' if record.media_type == 'MOVIE' else 'tv', match['id'])
    return ids is not None, ids


# Entry point

def entry_checked(entry: dict | None) -> date | None:
    try:
        return date.fromisoformat(entry['checked'])
    except (KeyError, ValueError, TypeError):
        return None


def turn_order(items: list, record_of, checked_of) -> list:
    """Who gets the request budget first: active shows, then never checked ones, then the oldest check.

    `checked_of(item)` is the date of the last answer, or None when there is none.
    """
    rank = {'ONGOING': 0, 'UPCOMING': 1}

    def key(item):
        record, checked = record_of(item), checked_of(item)
        return (not is_active(record), checked is not None, rank.get(record.status, 2),
                checked or date.min, -record.mal_id)
    return sorted(items, key=key)


def searchable(wanted: list[Record]) -> list[Record]:
    return [r for r in wanted if r.media_type in SEARCHABLE_TYPES and r.title]


def worth_searching(record: Record, today: date) -> bool:
    """Airing, upcoming or recent. Old finished shows would eat the budget and the open sources know them."""
    return is_active(record) or (record.year is not None and record.year >= today.year - RECENT_YEARS)


def lookup_order(todo: list[Record], searches: dict, today: date) -> list[Record]:
    todo = [r for r in todo if worth_searching(r, today)]

    def checked(record: Record) -> date | None:
        entry = searches.get(str(record.mal_id))
        return entry_checked(entry) if entry and entry_fits(entry, record) else None
    return turn_order(todo, lambda r: r, checked)


def drive(client: Client, api_key: str | None, work, findings: list[Finding], note_no_key: bool = True) -> bool:
    """Run the lookups when there is a key. Returns True when the cache may have changed."""
    if not api_key:
        if note_no_key:  # search_missing says it, so the build reports it once
            findings.append(Finding('tmdb', 'No TMDB API key set, only cached matches are used'))
        return False
    try:
        work()
    except _Stop as stop:
        findings.append(Finding('tmdb', str(stop), attention=stop.attention))
    return True


def finish(records: dict[int, Record], api_key: str | None, today: date, findings: list[Finding],
           ) -> tuple[SourceData | None, list[Finding]]:
    if not records and not api_key:
        return None, findings
    return SourceData('tmdb', today.isoformat(), records), findings


def search_missing(wanted: list[Record], api_key: str | None, cache_path: Path, today: date,
                   max_lookups: int = 400, get=default_get, sleep=time.sleep,
                   ) -> tuple[SourceData | None, list[Finding]]:
    cache = load_cache(cache_path)
    searches = cache['searches']
    todo = searchable(wanted)
    findings: list[Finding] = []
    client = Client(get, api_key or '', sleep, max_lookups)
    stats = {'looked_up': 0}

    if drive(client, api_key, lambda: run_lookups(client, lookup_order(todo, searches, today), searches, today, stats), findings):
        save_cache(cache_path, cache)

    records = {r.mal_id: record_from_ids(r.mal_id, clean_ids(searches[str(r.mal_id)]['ids']))
               for r in todo if usable_match(searches.get(str(r.mal_id)), r)}
    if api_key:
        findings.append(Finding('tmdb', f"TMDB title search: {stats['looked_up']} looked up, "
                                        f"{len(records)} matched in total, {max_lookups - client.left} requests"))
    return finish(records, api_key, today, findings)


# Filling IMDb and TVDB IDs for records that already have a TMDB ID

FOUND_RECHECK_DAYS = 180
EMPTY_RETRY_DAYS = 30


def tmdb_key(record: Record) -> tuple[str, int] | None:
    """('movie' or 'tv', TMDB ID). Movies are told apart by media type when both IDs exist."""
    movie, tv = record.ids.get('tmdb_movie'), record.ids.get('tmdb_show')
    if movie and (record.media_type == 'MOVIE' or not tv):
        return 'movie', int(movie)
    if tv:
        return 'tv', int(tv)
    return None


def missing_ids(record: Record, kind: str) -> list[str]:
    wanted = ['imdb'] + (['tvdb'] if kind == 'tv' else [])
    return [k for k in wanted if not record.ids.get(k)]


def external_entry_is_fresh(entry: dict, today: date) -> bool:
    limit = FOUND_RECHECK_DAYS if entry.get('ids') else EMPTY_RETRY_DAYS
    return entry_age_days(entry, today) < limit


def run_external_lookups(client: Client, keys: list[tuple[str, int]], cache: dict, today: date) -> None:
    for kind, tmdb_id in keys:
        if client.out_of_budget():
            break
        entry = cache.get(f'{kind}:{tmdb_id}')
        if entry and external_entry_is_fresh(entry, today):
            continue
        found = fetch_external_ids(client, kind, tmdb_id)
        if found is not None:
            cache[f'{kind}:{tmdb_id}'] = {'checked': today.isoformat(), 'ids': found}


def fill_external_ids(wanted: list[Record], api_key: str | None, cache_path: Path, today: date,
                      max_lookups: int = 400, get=default_get, sleep=time.sleep,
                      ) -> tuple[SourceData | None, list[Finding]]:
    cache = load_cache(cache_path)
    external = cache['external_ids']
    todo = [(r, k) for r in wanted if (k := tmdb_key(r)) and missing_ids(r, k[0])]
    todo = turn_order(todo, lambda item: item[0],
                      lambda item: entry_checked(external.get(f'{item[1][0]}:{item[1][1]}')))
    keys = list(dict.fromkeys(k for _, k in todo))  # a show shared by several MAL IDs is asked once
    findings: list[Finding] = []
    client = Client(get, api_key or '', sleep, max_lookups)

    if drive(client, api_key, lambda: run_external_lookups(client, keys, external, today), findings,
             note_no_key=False):
        save_cache(cache_path, cache)

    records = {}
    for record, (kind, tmdb_id) in todo:
        found = clean_ids((external.get(f'{kind}:{tmdb_id}') or {}).get('ids'))
        ids = {k: found[k] for k in missing_ids(record, kind) if k in found}
        if ids:
            records[record.mal_id] = record_from_ids(record.mal_id, ids)
    if api_key:
        findings.append(Finding('tmdb', f'TMDB external IDs: {len(keys)} shows and movies wanted, '
                                        f'{len(records)} records filled, {max_lookups - client.left} requests'))
    return finish(records, api_key, today, findings)


def usable_match(entry: dict | None, record: Record) -> bool:
    if not entry or not entry_fits(entry, record):
        return False
    ids = clean_ids(entry.get('ids'))
    return 'tmdb_show' in ids or 'tmdb_movie' in ids


def run_lookups(client: Client, todo: list[Record], cache: dict, today: date, stats: dict) -> None:
    for record in todo:
        if client.out_of_budget():
            break
        entry = cache.get(str(record.mal_id))
        if entry and entry_fits(entry, record) and entry_is_fresh(entry, record, today):
            continue
        answered, ids = look_up(client, record)
        stats['looked_up'] += 1
        if answered:
            cache[str(record.mal_id)] = make_entry(record, today, ids)
        elif entry and not entry_fits(entry, record):
            del cache[str(record.mal_id)]


def record_from_ids(mal_id: int, ids: dict) -> Record:
    return Record(mal_id=mal_id, ids=clean_ids(ids))
