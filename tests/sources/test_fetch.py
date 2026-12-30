import json
import os
import urllib.error
from datetime import date, datetime, time, timedelta
from email.message import Message
from pathlib import Path

import pytest

from mappings.sources import fetch

CONFIG = {
    'mydublist': {'url': 'http://x/dubs', 'required': False, 'min_records': 3},
    'fribb': {'url': 'http://x/fribb', 'required': True, 'min_records': 2},
}
TODAY = date(2026, 12, 30)


def dubs(count: int) -> bytes:
    return json.dumps({'dubbed': list(range(1, count + 1))}).encode()


def fribb(count: int) -> bytes:
    return json.dumps([{'mal_id': i} for i in range(1, count + 1)]).encode()


def fake(responses: dict):
    def fetcher(url):
        value = responses[url]
        if isinstance(value, Exception):
            raise value
        return value
    return fetcher


def load(tmp_path, responses, config=CONFIG):
    return fetch.load_all(config, tmp_path, fake(responses), today=TODAY)


GOOD = {'http://x/dubs': dubs(5), 'http://x/fribb': fribb(4)}


def test_success_saves_the_raw_copy(tmp_path):
    sources, findings = load(tmp_path, GOOD)
    assert set(sources) == {'mydublist', 'fribb'} and findings == []
    assert not sources['fribb'].from_cache
    assert (tmp_path / 'fribb.raw').read_bytes() == GOOD['http://x/fribb']
    assert list(tmp_path.glob('*.tmp')) == []


@pytest.mark.parametrize('bad', [
    urllib.error.HTTPError('http://x', 404, 'Not Found', Message(), None),
    b'[{"mal_id": 1}, {"mal_',  # truncated
    fribb(1),  # half-size
    b'{"not": "a list"}',
])
def test_failure_falls_back_to_the_cache(tmp_path, bad):
    load(tmp_path, GOOD)
    sources, findings = load(tmp_path, {**GOOD, 'http://x/fribb': bad})
    assert sources['fribb'].from_cache and len(sources['fribb'].records) == 4
    assert len(findings) == 1 and not findings[0].blocking and 'fribb' in findings[0].message
    assert (tmp_path / 'fribb.raw').read_bytes() == GOOD['http://x/fribb']  # the bad download did not replace it


def test_no_cache_required_source_is_blocking(tmp_path):
    sources, findings = load(tmp_path, {**GOOD, 'http://x/fribb': OSError('down')})
    assert 'fribb' not in sources and 'mydublist' in sources
    assert [(f.blocking, 'fribb' in f.message) for f in findings] == [(True, True)]


def test_no_cache_optional_source_is_not_blocking(tmp_path):
    sources, findings = load(tmp_path, {**GOOD, 'http://x/dubs': dubs(1)})
    assert 'mydublist' not in sources
    assert [f.blocking for f in findings] == [False]


def test_a_bad_cached_copy_is_not_used(tmp_path):
    (tmp_path / 'fribb.raw').write_bytes(b'garbage')
    sources, findings = load(tmp_path, {**GOOD, 'http://x/fribb': OSError('down')})
    assert 'fribb' not in sources and findings[0].blocking


def set_age(path, days):
    stamp = datetime.combine(TODAY - timedelta(days=days), time(12)).timestamp()
    os.utime(path, (stamp, stamp))


def test_unchanged_download_keeps_the_mtime(tmp_path):
    load(tmp_path, GOOD)
    set_age(tmp_path / 'fribb.raw', 20)
    before = (tmp_path / 'fribb.raw').stat().st_mtime
    load(tmp_path, GOOD)
    assert (tmp_path / 'fribb.raw').stat().st_mtime == before
    load(tmp_path, {**GOOD, 'http://x/fribb': fribb(5)})
    assert (tmp_path / 'fribb.raw').stat().st_mtime > before


def test_same_records_in_different_bytes_keep_the_mtime(tmp_path):
    # Wikidata's answer holds the query time, so its bytes always differ
    load(tmp_path, GOOD)
    stale = (tmp_path / 'fribb.raw').stat().st_mtime - 86400
    os.utime(tmp_path / 'fribb.raw', (stale, stale))
    load(tmp_path, {**GOOD, 'http://x/fribb': GOOD['http://x/fribb'] + b' '})
    assert (tmp_path / 'fribb.raw').stat().st_mtime == stale


def test_frozen_source_needs_attention_even_when_downloads_work(tmp_path):
    load(tmp_path, GOOD)
    set_age(tmp_path / 'fribb.raw', 31)
    findings = load(tmp_path, GOOD)[1]
    assert len(findings) == 1 and findings[0].attention and not findings[0].blocking
    assert 'fribb' in findings[0].message and '31 days' in findings[0].message


def test_dead_source_with_a_cache_needs_attention_only_after_the_limit(tmp_path):
    down = {**GOOD, 'http://x/fribb': OSError('down')}
    load(tmp_path, GOOD)
    set_age(tmp_path / 'fribb.raw', 1)
    findings = load(tmp_path, down)[1]
    assert [f.attention for f in findings] == [False]  # a one-day failure is only a warning
    set_age(tmp_path / 'fribb.raw', 40)
    assert [f.attention for f in load(tmp_path, down)[1]] == [False, True]


def test_limit_is_per_source(tmp_path):
    config = {'fribb': {**CONFIG['fribb'], 'max_age_days': 45}}
    load(tmp_path, GOOD, config)
    set_age(tmp_path / 'fribb.raw', 40)
    assert load(tmp_path, GOOD, config)[1] == []
    set_age(tmp_path / 'fribb.raw', 46)
    assert [f.attention for f in load(tmp_path, GOOD, config)[1]] == [True]


def test_a_missing_optional_source_needs_attention(tmp_path):
    sources, findings = load(tmp_path, {**GOOD, 'http://x/dubs': OSError('down')})
    assert 'mydublist' not in sources
    assert [(f.blocking, f.attention) for f in findings] == [(False, True)]


def test_as_of_no_longer_decides_the_age(tmp_path):
    config = {'offline_database': {'url': 'http://x/aod', 'required': True, 'min_records': 1}}
    entry = {'sources': ['https://myanimelist.net/anime/1'], 'title': 'T'}
    raw = json.dumps({'lastUpdate': '2026-01-01', 'data': [entry]}).encode()
    sources, findings = load(tmp_path, {'http://x/aod': raw}, config)
    assert sources['offline_database'].as_of == '2026-01-01' and findings == []


def test_anibridge_stuck_on_an_old_release_tag_is_caught(tmp_path):
    # the URL pins release v3; once v4 ships, v3 stops changing and the age rule fires
    config = {'anibridge': {'url': 'http://x/v3', 'required': False, 'min_records': 1, 'max_age_days': 30}}
    raw = json.dumps({'$meta': {'schema_version': '3.0.3', 'generated_on': '2026-12-01T00:00:00Z'},
                      'mal:1': {'anilist:2': {}}}).encode()
    load(tmp_path, {'http://x/v3': raw}, config)
    set_age(tmp_path / 'anibridge.raw', 29)
    assert load(tmp_path, {'http://x/v3': raw}, config)[1] == []
    set_age(tmp_path / 'anibridge.raw', 31)
    findings = load(tmp_path, {'http://x/v3': raw}, config)[1]
    assert [f.attention for f in findings] == [True] and 'anibridge' in findings[0].message


def test_default_download_retries_then_honours_retry_after():
    calls, waits = [], []

    class Response:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'ok'

    def opener(request, timeout):
        calls.append(request.get_header('User-agent'))
        if len(calls) < 3:
            headers = Message()
            headers['Retry-After'] = '7'
            raise urllib.error.HTTPError(request.full_url, 429 if len(calls) == 1 else 503, 'busy', headers, None)
        return Response()

    assert fetch.download('http://x', opener=opener, sleep=waits.append) == b'ok'
    assert calls == ['otaku-mappings'] * 3 and waits == [7, 7]


def test_default_download_gives_up_and_does_not_retry_404():
    waits, calls = [], []

    def failing(request, timeout):
        calls.append(1)
        raise urllib.error.URLError('down')

    with pytest.raises(urllib.error.URLError):
        fetch.download('http://x', opener=failing, sleep=waits.append)
    assert len(calls) == 3 and len(waits) == 2

    calls.clear()

    def not_found(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError('http://x', 404, 'nf', Message(), None)

    with pytest.raises(urllib.error.HTTPError):
        fetch.download('http://x', opener=not_found, sleep=waits.append)
    assert len(calls) == 1
