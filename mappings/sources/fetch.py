"""Download every source, falling back to the last good copy when something is wrong."""
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path

from mappings.model import Finding, SourceData
from mappings.sources import READERS
from mappings.sources._common import write_atomically

USER_AGENT = 'otaku-mappings'
ACCEPT = 'application/sparql-results+json, application/json;q=0.9, */*;q=0.5'  # SPARQL endpoints need this
TIMEOUT_SECONDS = 60
TRIES = 3
MAX_RETRY_WAIT = 60
DEFAULT_MAX_AGE_DAYS = 30


def download(url: str, *, opener=urllib.request.urlopen, sleep=time.sleep, tries: int = TRIES) -> bytes:
    """GET with a timeout; retries server errors and rate limits with a growing wait."""
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': ACCEPT})
    for attempt in range(1, tries + 1):
        try:
            with opener(request, timeout=TIMEOUT_SECONDS) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if attempt == tries or not retryable(error.code):
                raise
            sleep(retry_wait(error, attempt))
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == tries:
                raise
            sleep(2 ** attempt)
    raise AssertionError('unreachable')


def retryable(status: int) -> bool:
    return status == 429 or status >= 500


def retry_wait(error: urllib.error.HTTPError, attempt: int) -> float:
    header = error.headers.get('Retry-After') if error.headers else None
    if header and header.strip().isdigit():
        return min(int(header.strip()), MAX_RETRY_WAIT)
    return 2 ** attempt


def load_all(config: dict, cache_dir: Path, fetch: Callable[[str], bytes] = download,
             today: date | None = None) -> tuple[dict[str, SourceData], list[Finding]]:
    """Read every source. `<name>.raw` is only rewritten when its records change, so its mtime is
    the last time the source changed. A copy that has not changed for max_age_days is a dead or
    frozen source, whether the download works or not."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    today = today or date.today()
    sources: dict[str, SourceData] = {}
    findings: list[Finding] = []
    for name, settings in config.items():
        data = load_one(name, settings, cache_dir, fetch, findings)
        if data:
            sources[name] = data
            findings.extend(frozen_findings(name, cache_dir / f'{name}.raw', settings, today))
    return sources, findings


def load_one(name: str, settings: dict, cache_dir: Path, fetch, findings: list[Finding]) -> SourceData | None:
    cache_path = cache_dir / f'{name}.raw'
    try:
        raw = fetch(settings['url'])
        data = read_checked(name, raw, settings)
    except Exception as error:
        problem = f'{type(error).__name__}: {error}'
    else:
        try:
            if not same_content(name, cache_path, raw, data):
                write_atomically(cache_path, raw)
        except OSError as error:
            findings.append(Finding(f'source:{name}', f'{name}: could not save the cached copy: {error}'))
        return data
    cached = read_cache(name, cache_path, settings)
    if cached:
        findings.append(Finding(f'source:{name}', f'{name}: {problem}; using the last good copy', blocking=False))
        return cached
    required = bool(settings.get('required'))
    findings.append(Finding(f'source:{name}', f'{name}: {problem}; no usable cached copy',
                            blocking=required, attention=not required))
    return None


def same_content(name: str, path: Path, raw: bytes, data: SourceData) -> bool:
    """Compares the records too, because some answers hold a query time and are never byte-identical."""
    try:
        cached = path.read_bytes()
        return cached == raw or READERS[name](cached).records == data.records
    except Exception:
        return False


def read_checked(name: str, raw: bytes, settings: dict) -> SourceData:
    data = READERS[name](raw)
    minimum = settings.get('min_records', 0)
    if len(data.records) < minimum:
        raise ValueError(f'only {len(data.records)} records, expected at least {minimum}')
    return data


def read_cache(name: str, path: Path, settings: dict) -> SourceData | None:
    try:
        data = read_checked(name, path.read_bytes(), settings)
    except Exception:
        return None
    data.from_cache = True
    return data


def frozen_findings(name: str, path: Path, settings: dict, today: date) -> list[Finding]:
    """Attention when the copy has not changed for longer than max_age_days (the mtime is the last change)."""
    try:
        changed = date.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return []
    limit = settings.get('max_age_days', DEFAULT_MAX_AGE_DAYS)
    age = (today - changed).days
    if age <= limit:
        return []
    return [Finding(f'source:{name}', f'{name}: no change for {age} days (last changed {changed.isoformat()}, '
                                      f'limit {limit}), so the source may be dead or frozen', attention=True)]
