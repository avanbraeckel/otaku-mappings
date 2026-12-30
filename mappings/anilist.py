"""Small live check against AniList: which AniList ID does each MAL ID have?

Only used to verify our own links. The data is never stored or published.
"""
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

API_URL = 'https://graphql.anilist.co'
PER_PAGE = 50
PAGE_DELAY = 2.0
USER_AGENT = 'otaku-mappings-check/1.0'

QUERY = """
query ($page: Int, $status: MediaStatus) {
  Page(page: $page, perPage: 50) {
    pageInfo { hasNextPage }
    media(type: ANIME, status: $status, isAdult: false, sort: POPULARITY_DESC) { id idMal }
  }
}
"""

# Two AniList entries can share one MAL ID, so this asks for every entry of the given MAL IDs.
LOOKUP_QUERY = """
query ($page: Int, $ids: [Int]) {
  Page(page: $page, perPage: 50) {
    pageInfo { hasNextPage }
    media(type: ANIME, idMal_in: $ids) { id idMal }
  }
}
"""

# (status filter, how many shows to read): all airing, then the popular upcoming and overall.
DEFAULT_PLAN = (('RELEASING', 500), ('NOT_YET_RELEASED', 200), (None, 200))


@dataclass
class Reply:
    """What the HTTP function returns. `data` is the decoded JSON body, if any."""
    status: int
    data: dict | None = None
    retry_after: float | None = None


Http = Callable[[dict], Reply]


def post_json(payload: dict, timeout: float = 30) -> Reply:
    request = urllib.request.Request(
        API_URL,
        json.dumps(payload).encode(),
        {'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return Reply(response.status, json.load(response))
    except urllib.error.HTTPError as error:
        retry = error.headers.get('Retry-After')
        return Reply(error.code, None, float(retry) if retry and retry.isdigit() else None)
    except (OSError, ValueError):
        return Reply(0)


def _well_formed(page) -> bool:
    return (isinstance(page, dict) and isinstance(page.get('media'), list)
            and isinstance(page.get('pageInfo'), dict)
            and all(isinstance(m, dict) for m in page['media']))


def _read_page(http: Http, sleep, query: str, variables: dict, tries: int, max_wait: float) -> dict | None:
    payload = {'query': query, 'variables': variables}
    for attempt in range(tries):
        reply = http(payload)
        body = (reply.data or {}).get('data') or {}
        page = body.get('Page') if isinstance(body, dict) else None
        if reply.status == 200 and _well_formed(page):
            return page
        if reply.status == 400 or attempt == tries - 1:
            return None  # a bad request will not get better, and retries are used up
        wait = reply.retry_after if reply.status == 429 and reply.retry_after else 5.0 * (attempt + 1)
        if wait > max_wait:
            return None
        sleep(wait)
    return None


def _read_shows(http: Http, sleep, status: str | None, limit: int, tries: int, max_wait: float):
    """Yield (mal_id, anilist_id) pairs, or raise LookupError when AniList keeps failing."""
    page = 1
    seen = 0
    while seen < limit:
        # A null status makes AniList return nothing, so leave it out.
        variables = {'page': page} if status is None else {'page': page, 'status': status}
        result = _read_page(http, sleep, QUERY, variables, tries, max_wait)
        if result is None:
            raise LookupError(f'AniList page {page} failed')
        for media in result['media']:
            seen += 1
            if media.get('idMal') and media.get('id'):
                yield media['idMal'], media['id']
        if not result['pageInfo'].get('hasNextPage'):
            return
        page += 1
        sleep(PAGE_DELAY)


def fetch_links(
    http: Http = post_json,
    sleep: Callable[[float], None] = time.sleep,
    plan: tuple = DEFAULT_PLAN,
    tries: int = 3,
    max_wait: float = 120.0,
) -> dict[int, set[int]] | None:
    """Return {mal_id: every AniList ID seen for it}, or None when AniList could not be read politely."""
    links: dict[int, set[int]] = {}
    try:
        for index, (status, limit) in enumerate(plan):
            if index:
                sleep(PAGE_DELAY)
            for mal_id, anilist_id in _read_shows(http, sleep, status, limit, tries, max_wait):
                links.setdefault(mal_id, set()).add(anilist_id)
    except LookupError:
        return None
    return links


def lookup_ids(
    mal_ids,
    http: Http = post_json,
    sleep: Callable[[float], None] = time.sleep,
    tries: int = 3,
    max_wait: float = 120.0,
) -> dict[int, set[int]] | None:
    """Ask AniList for every entry of these MAL IDs. None when AniList could not be read."""
    wanted = sorted(set(mal_ids))
    found: dict[int, set[int]] = {}
    try:
        for start in range(0, len(wanted), PER_PAGE):
            if start:
                sleep(PAGE_DELAY)
            page = 1
            while True:
                variables = {'page': page, 'ids': wanted[start:start + PER_PAGE]}
                result = _read_page(http, sleep, LOOKUP_QUERY, variables, tries, max_wait)
                if result is None:
                    return None
                for media in result['media']:
                    if media.get('idMal') and media.get('id'):
                        found.setdefault(media['idMal'], set()).add(media['id'])
                if not result['pageInfo'].get('hasNextPage'):
                    break
                page += 1
                sleep(PAGE_DELAY)
    except (TypeError, KeyError):
        return None
    return found
