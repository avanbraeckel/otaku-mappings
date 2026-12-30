"""Runs the whole build: read, merge, fill gaps, write, check."""
import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from mappings import anilist, tmdb
from mappings.checks import run_checks
from mappings.merge import merge
from mappings.model import Finding, MergeResult, Record, SourceData
from mappings.output import read_content_hash, read_rows, write_database, write_version
from mappings.prequels import inherit_show_ids
from mappings.report import build_report
from mappings.sources.fetch import download, load_all

DB_NAME = 'anime_mappings.db'
VERSION_NAME = 'version.json'
REPORT_NAME = 'report.md'
TMDB_CACHE_NAME = 'tmdb_cache.json'


@dataclass
class Options:
    config: Path
    work: Path
    out: Path
    previous: Path | None
    release: str
    now: datetime
    tmdb_key: str | None = None
    live_check: bool = True
    approve_changes: bool = False


@dataclass
class Outcome:
    ok: bool
    changed: bool
    findings: list[Finding]


def build(options: Options, fetch=download, fetch_links=anilist.fetch_links) -> Outcome:
    options.out.mkdir(parents=True, exist_ok=True)
    options.work.mkdir(parents=True, exist_ok=True)
    sources, findings = load_all(_config(options, 'sources'), options.work, fetch)
    if any(finding.blocking for finding in findings):
        return _finish(options, findings, None, sources)

    merged, tmdb_findings = _merge_and_fill(options, sources)
    db_path = options.out / DB_NAME
    write_database(merged.rows, db_path)
    findings += tmdb_findings + merged.findings + run_checks(
        db_path, options.previous, _config(options, 'golden'), _config(options, 'limits'),
        fetch_links() if options.live_check else None, options.approve_changes)
    write_version(db_path, options.out / VERSION_NAME, release=options.release,
                  built_at=options.now.strftime('%Y-%m-%dT%H:%M:%SZ'),
                  sources={name: data.as_of for name, data in sources.items()})
    return _finish(options, findings, db_path, sources)


def _config(options: Options, name: str):
    return json.loads((options.config / f'{name}.json').read_text(encoding='utf-8'))


def _merge_and_fill(options: Options, sources: dict[str, SourceData]) -> tuple[MergeResult, list[Finding]]:
    """Merge, then fill the gaps step by step. Each step only sees what is still missing."""
    overrides, absolute = _config(options, 'overrides'), set(_config(options, 'absolute_numbering'))
    today, cache = options.now.date(), options.work / TMDB_CACHE_NAME
    findings: list[Finding] = []
    merged = merge(sources, overrides, absolute)

    inherited = inherit_show_ids(merged.rows, sources, today)
    if inherited:
        sources['prequel'] = inherited
        merged = merge(sources, overrides, absolute)

    # Search first, so shows found by title get their IMDb and TVDB IDs in the second step
    for step, wanted in ((tmdb.search_missing, _without_tmdb), (tmdb.fill_external_ids, _without_external)):
        found, step_findings = step(wanted(merged, sources), options.tmdb_key, cache, today)
        findings += step_findings
        if found:
            sources['tmdb'] = _combine(sources.get('tmdb'), found)
            merged = merge(sources, overrides, absolute)
    return merged, findings


def _combine(first: SourceData | None, second: SourceData) -> SourceData:
    records = dict(first.records) if first else {}
    for mal_id, record in second.records.items():
        known = records.get(mal_id)
        ids = {**record.ids, **(known.ids if known else {})}
        records[mal_id] = Record(mal_id, ids=ids)
    return SourceData('tmdb', None, records)


def _without_tmdb(merged: MergeResult, sources) -> list[Record]:
    return [_describe(row.values, sources) for row in merged.rows.values()
            if row.values['themoviedb_id'] is None]


def _without_external(merged: MergeResult, sources) -> list[Record]:
    wanted = []
    for row in merged.rows.values():
        values = row.values
        if values['themoviedb_id'] is None:
            continue
        is_movie = values['global_media_type'] == 'movie'
        if values['imdb_id'] is None or (values['thetvdb_id'] is None and not is_movie):
            record = _describe(values, sources)
            record.ids['tmdb_movie' if is_movie else 'tmdb_show'] = values['themoviedb_id']
            wanted.append(record)
    return wanted


def _describe(values: dict, sources: dict[str, SourceData]) -> Record:
    details = sources['offline_database'].records.get(values['mal_id']) if 'offline_database' in sources else None
    return Record(
        values['mal_id'], title=values['mal_title'], media_type=values['anime_media_type'],
        status=values['status'], synonyms=details.synonyms if details else (),
        year=details.year if details else None, episodes=details.episodes if details else None)


def _finish(options: Options, findings: list[Finding], db_path: Path | None, sources) -> Outcome:
    rows = read_rows(db_path) if db_path else {}
    previous = _read_previous(options.previous)
    (options.out / REPORT_NAME).write_text(
        build_report(findings, rows, previous, sources.values()), encoding='utf-8')
    ok = not any(finding.blocking for finding in findings)
    changed = ok and read_content_hash(db_path) != read_content_hash(options.previous)
    return Outcome(ok=ok, changed=changed, findings=findings)


def _read_previous(path: Path | None) -> dict[int, dict] | None:
    try:
        return read_rows(path) if path else None
    except Exception:
        return None  # run_checks already reports a broken previous release


def write_github_output(outcome: Outcome) -> None:
    path = os.environ.get('GITHUB_OUTPUT')
    if path:
        attention = any(finding.attention for finding in outcome.findings)
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write(f'changed={str(outcome.changed).lower()}\nattention={str(attention).lower()}\n')
