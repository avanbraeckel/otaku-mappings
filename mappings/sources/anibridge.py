"""anibridge/anibridge-mappings (schema 3): `mal:<id>` -> {target: {mal episodes: target episodes}}."""
import re

from mappings.model import EpisodeRange, SourceData
from mappings.sources._common import RecordBuilder, expect, imdb_id, load_json, positive_int

NAME = 'anibridge'
SUPPORTED_MAJOR = 3
OPEN_ENDED = 10 ** 6  # counts as "covers a lot" when picking the main show

# target provider -> key in Record.ids
ID_TARGETS = {'anilist': 'anilist', 'anidb': 'anidb', 'tvdb_show': 'tvdb', 'tmdb_show': 'tmdb_show',
              'tmdb_movie': 'tmdb_movie', 'imdb': 'imdb'}
RANGE_PROVIDERS = {'tvdb_show': 'tvdb', 'tmdb_show': 'tmdb_show'}
SEASON_PATTERN = re.compile(r's(\d+)')
SEGMENT_PATTERN = re.compile(r'(\d+)(?:-(\d*))?')


def parse(raw: bytes) -> SourceData:
    document = expect(load_json(raw), dict, 'anibridge top level')
    meta = expect(document.get('$meta'), dict, 'anibridge $meta')
    check_version(meta.get('schema_version'))
    builder = RecordBuilder(NAME)
    for key, targets in document.items():
        mal_id = mal_id_of(key)
        if mal_id and isinstance(targets, dict):
            add_mal(builder, mal_id, targets)
    generated = meta.get('generated_on')
    return builder.build(generated[:10] if isinstance(generated, str) else None)


def check_version(version) -> None:
    major = str(version).split('.')[0]
    if major != str(SUPPORTED_MAJOR):
        raise ValueError(f'anibridge schema_version {version!r}, expected {SUPPORTED_MAJOR}.x')


def mal_id_of(key: str) -> int | None:
    kind, _, rest = key.partition(':')
    return positive_int(rest) if kind == 'mal' else None


class Target:
    """One `provider:id[:scope]` descriptor with its mapped MAL episodes."""

    def __init__(self, provider: str, value: int | str, scope: str | None, ranges: tuple[EpisodeRange, ...], covered: int, first: int):
        self.provider, self.value, self.scope = provider, value, scope
        self.ranges, self.covered, self.first = ranges, covered, first

    @property
    def season(self) -> int | None:
        return scope_season(self.scope or '')


def parse_target(descriptor: str, mapping) -> Target | None:
    provider, _, rest = descriptor.partition(':')
    value_text, _, scope = rest.partition(':')
    if provider == 'imdb_movie':
        value = imdb_id(value_text)
        provider = 'imdb'
    elif provider == 'anidb':
        value = positive_int(value_text) if scope == 'R' else None
    else:
        value = positive_int(value_text)
    if value is None:
        return None
    pairs = mapping.items() if isinstance(mapping, dict) else ()
    ranges, covered, first = [], 0, OPEN_ENDED
    for source, target in pairs:
        if not (isinstance(source, str) and isinstance(target, str)):
            continue
        covered += covered_episodes(source)
        first = min(first, first_episode(source))
        if provider in RANGE_PROVIDERS and scope_season(scope) is not None:
            ranges.extend(episode_ranges(RANGE_PROVIDERS[provider], value, scope_season(scope), source, target))
    return Target(provider, value, scope or None, tuple(ranges), covered, first)


def scope_season(scope: str) -> int | None:
    match = SEASON_PATTERN.fullmatch(scope or '')
    return int(match[1]) if match else None


def covered_episodes(source: str) -> int:
    parsed = parse_segment(source)
    if not parsed:
        return 0
    start, end = parsed
    return OPEN_ENDED if end is None else end - start + 1


def first_episode(source: str) -> int:
    parsed = parse_segment(source)
    return parsed[0] if parsed else OPEN_ENDED


def parse_segment(text: str) -> tuple[int, int | None] | None:
    """'5' -> (5, 5), '1-12' -> (1, 12), '14-' -> (14, None)."""
    match = SEGMENT_PATTERN.fullmatch(text.strip())
    if not match:
        return None
    start = int(match[1])
    if match[2] is None:
        return start, start
    end = int(match[2]) if match[2] else None
    if start < 1 or (end is not None and end < start):
        return None
    return start, end


def episode_ranges(provider: str, series_id: int, season: int, source: str, target: str) -> list[EpisodeRange]:
    """Split one mapping into plain 1:1 runs. Ratios (episodes that do not map one to one) are skipped."""
    source_part = parse_segment(source)
    if '|' in target or not source_part or source_part[0] < 1:
        return []
    segments = [parse_segment(s) for s in target.split(',')]
    if not segments or None in segments:
        return []
    start, end = source_part
    if end is None:
        if len(segments) != 1 or segments[0][1] is not None:
            return []
        return [EpisodeRange(provider, series_id, season, start, None, segments[0][0], None)]
    return split_segments(provider, series_id, season, start, end, segments)


def split_segments(provider, series_id, season, start, end, segments) -> list[EpisodeRange]:
    lengths = [None if seg_end is None else seg_end - seg_start + 1 for seg_start, seg_end in segments]
    if len(segments) == 1 and lengths[0] is None:
        lengths = [end - start + 1]
        segments = [(segments[0][0], segments[0][0] + lengths[0] - 1)]
    if None in lengths or sum(lengths) != end - start + 1:
        return []
    ranges, source_start = [], start
    for (target_start, target_end), length in zip(segments, lengths):
        ranges.append(EpisodeRange(provider, series_id, season, source_start, source_start + length - 1, target_start, target_end))
        source_start += length
    return ranges


def add_mal(builder: RecordBuilder, mal_id: int, descriptors: dict) -> None:
    targets = [t for t in (parse_target(d, m) for d, m in descriptors.items()) if t]
    ids, season = {}, None
    for provider, key in ID_TARGETS.items():
        chosen = main_target([t for t in targets if t.provider == provider])
        if chosen:
            ids[key] = chosen.value
            if provider == 'tvdb_show':
                season = chosen.season
    ranges = tuple(r for t in targets for r in t.ranges)
    if ids or ranges:
        builder.add(mal_id, ids, ranges=ranges, tvdb_season=season)


def main_target(candidates: list[Target]) -> Target | None:
    """The show covering most MAL episodes (all its seasons counted); a regular season beats season 0.

    Returns the show's target that starts earliest, so its season is the one MAL episode 1 sits in.
    """
    by_show: dict = {}
    for target in candidates:
        by_show.setdefault(target.value, []).append(target)
    if not by_show:
        return None
    def show_key(item):
        value, targets = item
        return (all(t.season == 0 for t in targets), -sum(t.covered for t in targets), str(value).zfill(12))
    _, targets = min(by_show.items(), key=show_key)
    return min(targets, key=lambda t: (t.season == 0, t.first, -t.covered))
