"""Markdown summary of a build: job summary, release notes and issue text."""
from mappings.checks import ID_COLUMNS, filled
from mappings.model import COLUMNS, Finding

EXAMPLES = 5


def _summary(findings: list[Finding], shows: int) -> str:
    blocking = [f for f in findings if f.blocking]
    attention = [f for f in findings if f.attention and not f.blocking]
    warnings = len(findings) - len(blocking) - len(attention)
    if blocking:
        return (f'# Build blocked: {shows:,} shows, {len(blocking)} blocking\n\n'
                'Nothing was published. The last good release stays.')
    notes = [text for count, text in ((warnings, f'{warnings} warnings'), (len(attention), f'{len(attention)} need attention')) if count]
    return f'# {shows:,} shows, all checks passed' + (f' ({", ".join(notes)})' if notes else '')


def _bullets(findings: list[Finding]) -> str:
    return '\n'.join(f'- **{f.check}**: {f.message}' for f in findings)


def _section(title: str, findings: list[Finding]) -> str:
    return f'## {title}\n\n{_bullets(findings)}' if findings else ''


def _coverage_line(column: str, rows, previous) -> str:
    now = filled(rows, column)
    share = f'{100 * now / len(rows):.1f}%' if rows else '-'
    if previous is None:
        return f'| {column} | {now} | {share} | n/a |'
    change = now - filled(previous, column)
    return f'| {column} | {now} | {share} | {change:+d} |'


def _coverage_section(rows, previous) -> str:
    head = f'## Coverage\n\n{len(rows)} shows'
    if previous is not None:
        head += f' ({len(rows) - len(previous):+d} since the previous release)'
    lines = ['| Column | Filled | Share | Change |', '|---|---|---|---|']
    lines += [_coverage_line(column, rows, previous) for column in COLUMNS[1:]]
    return head + '\n\n' + '\n'.join(lines)


def _source_line(source) -> str:
    as_of = source.as_of or 'date unknown'
    note = ' (download failed, last good copy used)' if source.from_cache else ''
    return f'- {source.name}: {as_of}{note}'


def _sources_section(sources) -> str:
    if not sources:
        return ''
    return '## Sources\n\n' + '\n'.join(_source_line(s) for s in sources)


def _title(row: dict) -> str:
    return row.get('mal_title') or 'untitled'


def _changed_values(old: dict, new: dict) -> list[str]:
    return [
        f'{column} {old[column]} -> {new.get(column)}'
        for column in ID_COLUMNS
        if old.get(column) is not None and new.get(column) != old[column]
    ]


def _show_line(mal_id: int, row: dict, detail: str = '') -> str:
    return f'- MAL {mal_id}: {_title(row)}{detail}'


def _list(label: str, lines: list[str]) -> str:
    if not lines:
        return f'{label}: 0'
    more = f'\n- ... and {len(lines) - EXAMPLES} more' if len(lines) > EXAMPLES else ''
    return f'{label}: {len(lines)}\n' + '\n'.join(lines[:EXAMPLES]) + more


def _changes_section(rows, previous) -> str:
    if previous is None:
        return '## Changes\n\nNo previous release to compare with.'
    added = [_show_line(m, rows[m]) for m in sorted(rows.keys() - previous.keys())]
    removed = [_show_line(m, previous[m]) for m in sorted(previous.keys() - rows.keys())]
    changed = []
    for mal_id in sorted(rows.keys() & previous.keys()):
        diff = _changed_values(previous[mal_id], rows[mal_id])
        if diff:
            changed.append(_show_line(mal_id, rows[mal_id], f' ({"; ".join(diff[:3])})'))
    parts = [_list('Added', added), _list('Removed', removed), _list('IDs changed or removed', changed)]
    return '## Changes\n\n' + '\n\n'.join(parts)


def build_report(findings: list[Finding], rows: dict[int, dict], previous_rows: dict[int, dict] | None, sources) -> str:
    blocking = [f for f in findings if f.blocking]
    attention = [f for f in findings if f.attention and not f.blocking]
    warnings = [f for f in findings if not f.blocking and not f.attention]
    parts = [
        _summary(findings, len(rows)),
        _section('Blocking', blocking),
        _coverage_section(rows, previous_rows),
        _changes_section(rows, previous_rows),
        _sources_section(sources),
        _section('Needs attention', attention),
        _section('Warnings', warnings),
    ]
    return '\n\n'.join(part for part in parts if part) + '\n'
