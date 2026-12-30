"""Combine the per-source records into one row per MAL ID."""
from collections import defaultdict, deque
from dataclasses import dataclass, field

from mappings.episodes import episode_columns, pick_range
from mappings.model import (COLUMNS, ID_KEYS, MEDIA_TYPES, UNIQUE_KEYS, Finding, MergeResult, Row,
                            SourceData)

# Sources that may claim a MAL ID. mydublist and tmdb only add detail to existing rows.
CLAIMING_SOURCES = ('animeapi', 'fribb', 'offline_database', 'animap', 'anibridge')

# Which sources may vote for each key, best first. The first one wins a tie.
# animeapi and fribb both copy the offline database, so they count as one vote when they agree.
# Checked against the real data:
# - anibridge is the odd one out for anilist and anidb (it lists several entries per show), so it is last.
# - fribb reuses the series IMDb ID for movies and OVAs, anibridge and animeapi give the entry's own.
# - animeapi often gives an entry-level TMDB show where the rest agree on the series.
# - only animeapi has Trakt.
# - wikidata is curated by hand per entry and independent of the rest, so it goes first. It never claims a row.
KEY_RANK = {
    'anilist': ('wikidata', 'animap', 'offline_database', 'animeapi', 'fribb', 'anibridge'),
    'kitsu': ('wikidata', 'offline_database', 'animeapi', 'fribb'),
    'simkl': ('offline_database', 'animeapi', 'fribb'),
    'anidb': ('wikidata', 'offline_database', 'animap', 'fribb', 'animeapi', 'anibridge'),
    'tvdb': ('wikidata', 'animap', 'fribb', 'anibridge', 'animeapi', 'prequel', 'tmdb'),
    'tmdb_show': ('wikidata', 'anibridge', 'fribb', 'animeapi', 'prequel', 'tmdb'),
    'tmdb_movie': ('wikidata', 'anibridge', 'fribb', 'animeapi', 'tmdb'),
    'imdb': ('wikidata', 'anibridge', 'animeapi', 'fribb', 'tmdb', 'prequel'),
    'trakt': ('animeapi',),
    'tvdb_season': ('anibridge', 'animap', 'fribb'),
}
# Plain facts about the show (title, type, status, ...): offline database first.
FIELD_RANK = ('offline_database', 'animeapi', 'animap', 'fribb', 'anibridge', 'tmdb')
RANGE_RANK = ('anibridge', 'animap', 'fribb', 'animeapi')

COLUMN_OF_KEY = {
    'anilist': 'anilist_id', 'kitsu': 'kitsu_id', 'anidb': 'anidb_id', 'simkl': 'simkl_id',
    'tvdb': 'thetvdb_id', 'imdb': 'imdb_id', 'trakt': 'trakt_id',
}
OVERRIDE_KEYS = ID_KEYS + ('title', 'tvdb_season', 'media_type')
MAX_EXAMPLES = 5
FORCED = ('override',)
# Gap fillers: they supply a value only when no real source has one, and never add votes.
WEAK_SOURCES = ('tmdb', 'prequel')
# animeapi and fribb copy the offline database, so they vote once. Counting families per key
# (offline database with both for AniList and friends, Anime-Lists for TVDB/TMDB/IMDb) measured the same or worse.
COPY_FAMILY = {'fribb': 'offline_database_copy', 'animeapi': 'offline_database_copy'}
NO_VALUE = 'UNKNOWN'


# ---------- overrides ----------

def parse_overrides(overrides: dict) -> dict[int, dict]:
    """Check the overrides file and return it keyed by MAL ID. Raises ValueError naming the MAL ID."""
    parsed = {}
    for raw_id, entry in overrides.items():
        mal_id = _override_mal_id(raw_id)
        if not isinstance(entry, dict):
            raise ValueError(f'override for MAL {mal_id}: expected an object')
        fixes = {}
        for key, value in entry.items():
            if key == 'note':
                continue
            if key not in OVERRIDE_KEYS:
                raise ValueError(f'override for MAL {mal_id}: unknown key {key!r}')
            _check_override_value(mal_id, key, value)
            fixes[key] = value
        parsed[mal_id] = fixes
    return parsed


def _override_mal_id(raw_id) -> int:
    if not str(raw_id).isdigit() or int(raw_id) <= 0:
        raise ValueError(f'override key {raw_id!r} is not a MAL ID')
    return int(raw_id)


def _check_override_value(mal_id: int, key: str, value) -> None:
    if value is None:
        return
    if key == 'imdb':
        ok = isinstance(value, str) and value.startswith('tt') and value[2:].isdigit()
    elif key == 'title':
        ok = isinstance(value, str) and value.strip() != ''
    elif key == 'media_type':
        ok = value in MEDIA_TYPES
    elif key == 'tvdb_season':
        ok = value == 'a' or _is_int(value) and value >= 0
    else:
        ok = _is_int(value) and value > 0
    if not ok:
        raise ValueError(f'override for MAL {mal_id}: bad value {value!r} for {key!r}')


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------- voting ----------

@dataclass(frozen=True)
class Candidate:
    value: int | str
    sources: tuple[str, ...]
    votes: int
    rank: int  # position of the best supporting source in the key's table, lower is better

    @property
    def forced(self) -> bool:
        return self.sources == FORCED


def count_votes(sources) -> int:
    return len({COPY_FAMILY.get(name, name) for name in sources})


def rank_candidates(claims, key: str) -> list[Candidate]:
    """Turn (source, value) claims into candidates, best first."""
    table = KEY_RANK[key]
    by_value = defaultdict(set)
    for source, value in claims:
        if source in table:
            by_value[value].add(source)
    weak = set(WEAK_SOURCES)
    has_strong = any(names - weak for names in by_value.values())
    found = []
    for value, names in by_value.items():
        voters = names - weak if has_strong else names
        if voters:
            found.append(Candidate(value, tuple(sorted(names)), count_votes(voters),
                                   min(table.index(n) for n in names)))
    return sorted(found, key=lambda c: (-c.votes, c.rank, str(c.value)))


def id_claims(recs: dict, key: str):
    return [(name, rec.ids[key]) for name, rec in recs.items() if rec.ids.get(key) is not None]


def first_field(recs: dict, attr: str):
    """(value, source) from the best source that has one. UNKNOWN only counts when nothing else does."""
    fallback = (None, None)
    for name in FIELD_RANK:
        value = getattr(recs[name], attr, None) if name in recs else None
        if value in (None, ''):
            continue
        if value == NO_VALUE:
            fallback = fallback if fallback[0] else (value, name)
            continue
        return value, name
    return fallback


# ---------- one MAL ID ----------

@dataclass
class Entry:
    mal_id: int
    recs: dict
    fixes: dict
    candidates: dict = field(default_factory=dict)  # key -> ranked candidates
    chosen: dict = field(default_factory=dict)  # key -> Candidate or None
    values: dict = field(default_factory=dict)
    provenance: dict = field(default_factory=dict)
    season: int | str | None = None
    season_sources: tuple = ()
    range: object = None
    range_source: str | None = None
    media_type: str | None = None
    media_sources: tuple = ()

    def claimed_by(self) -> list[str]:
        return [name for name in CLAIMING_SOURCES if name in self.recs]

    def year(self):
        return first_field(self.recs, 'year')[0]


def pick_title(recs: dict, fixes: dict):
    if fixes.get('title'):
        return fixes['title'], FORCED
    title, source = first_field(recs, 'title')
    return title, (source,) if source else ()


def build_candidates(entry: Entry) -> None:
    for key in ID_KEYS:
        if key in entry.fixes:
            value = entry.fixes[key]
            entry.candidates[key] = [] if value is None else [Candidate(value, FORCED, 99, -1)]
        else:
            entry.candidates[key] = rank_candidates(id_claims(entry.recs, key), key)
    for key in ID_KEYS:
        if key not in UNIQUE_KEYS:
            entry.chosen[key] = entry.candidates[key][0] if entry.candidates[key] else None


def choose_season(entry: Entry, absolute_ids: set) -> None:
    tvdb = entry.chosen['tvdb']
    if tvdb is None:
        return
    if 'tvdb_season' in entry.fixes:
        entry.season, entry.season_sources = entry.fixes['tvdb_season'], FORCED
    elif entry.mal_id in absolute_ids:
        entry.season, entry.season_sources = 'a', ('absolute_numbering',)
    else:
        found = rank_candidates(season_claims(entry.recs, tvdb.value), 'tvdb_season')
        if found:
            entry.season, entry.season_sources = found[0].value, found[0].sources
    if isinstance(entry.season, int):
        choose_range(entry, tvdb.value)


def season_claims(recs: dict, tvdb_id: int):
    claims = []
    for name, rec in recs.items():
        if rec.ids.get('tvdb') != tvdb_id:
            continue
        rng = pick_range(rec.ranges, tvdb_id)
        season = rng.season if rng else rec.tvdb_season
        if season is not None:
            claims.append((name, season))
    return claims


def choose_range(entry: Entry, tvdb_id: int) -> None:
    for name in RANGE_RANK:
        rec = entry.recs.get(name)
        rng = pick_range(rec.ranges, tvdb_id, entry.season) if rec else None
        if rng:
            entry.range, entry.range_source = rng, name
            return


# ---------- unique IDs ----------

def anidb_position(entry: Entry) -> tuple:
    """Earlier parts first: episodes start at 1, then lower season, then older year."""
    start = entry.range.target_start if entry.range else 1
    season = entry.season if isinstance(entry.season, int) else (0 if entry.season == 'a' else 99)
    return start, season, entry.year() or 9999


def preference(entry: Entry, key: str, candidate: Candidate) -> tuple:
    position = anidb_position(entry) if key == 'anidb' else ()
    return (0 if candidate.forced else 1, -candidate.votes, position, entry.mal_id)


def resolve_unique(entries: dict[int, Entry], key: str) -> list[tuple]:
    """Give each value to one MAL ID. Returns (mal_id, lost_value, winner_mal_id) for every loss.

    Rows propose their best candidate, a value keeps the row it likes most, and rows that lose
    move to their next candidate. The outcome does not depend on the order rows are handled in.
    """
    nxt = {mal: 0 for mal in entries}
    holder: dict = {}
    losses = []
    queue = deque(sorted(entries))
    while queue:
        mal = queue.popleft()
        entry = entries[mal]
        options = entry.candidates[key]
        while nxt[mal] < len(options):
            cand = options[nxt[mal]]
            current = holder.get(cand.value)
            if current is None:
                holder[cand.value] = mal
                break
            rival = entries[current]
            rival_cand = rival.candidates[key][nxt[current]]
            if preference(entry, key, cand) < preference(rival, key, rival_cand):
                holder[cand.value] = mal
                losses.append((current, cand.value, mal))
                nxt[current] += 1
                queue.append(current)
                break
            losses.append((mal, cand.value, current))
            nxt[mal] += 1
    for mal, entry in entries.items():
        options = entry.candidates[key]
        entry.chosen[key] = options[nxt[mal]] if nxt[mal] < len(options) else None
    return losses


# ---------- building rows ----------

def choose_tmdb(entry: Entry) -> tuple[int | None, str | None, tuple]:
    """(themoviedb_id, 'movie' or 'show', sources) following the media type."""
    show, movie = entry.chosen['tmdb_show'], entry.chosen['tmdb_movie']
    episodes = first_field(entry.recs, 'episodes')[0]
    if entry.media_type == 'MOVIE':
        order = ('movie', 'show')
    elif entry.media_type in ('TV', 'ONA'):
        order = ('show', 'movie')
    elif movie and (episodes or 1) == 1:
        order = ('movie', 'show')  # a one-off OVA or special is a TMDB movie
    else:
        order = ('show', 'movie') if entry.chosen['tvdb'] else ('movie', 'show')
    kinds = {'show': show, 'movie': movie}
    for kind in order:
        if kinds[kind]:
            return kinds[kind].value, kind, kinds[kind].sources
    return None, None, ()


def fill_row(entry: Entry, absolute: bool) -> Row:
    recs, prov, values = entry.recs, {}, {}

    def put(column, value, sources):
        values[column] = value
        if value is not None and sources:
            prov[column] = tuple(sources)

    put('mal_id', entry.mal_id, entry.claimed_by())
    dub_sources = [name for name, rec in recs.items() if rec.dubbed]
    put('mal_dub_id', entry.mal_id if dub_sources else None, dub_sources)
    for key, column in COLUMN_OF_KEY.items():
        cand = entry.chosen[key]
        put(column, cand.value if cand else None, cand.sources if cand else ())
    title, title_sources = pick_title(recs, entry.fixes)
    put('mal_title', title, title_sources)
    for column, attr in (('mal_picture', 'picture'), ('duration', 'duration'), ('score', 'score'),
                         ('status', 'status')):
        value, source = first_field(recs, attr)
        put(column, value, (source,) if source else ())
    put('anime_media_type', entry.media_type, entry.media_sources)

    tmdb_id, kind, tmdb_sources = choose_tmdb(entry)
    put('themoviedb_id', tmdb_id, tmdb_sources)
    if kind is None:
        kind = 'movie' if entry.media_type == 'MOVIE' else 'show'
    put('global_media_type', kind, tmdb_sources or entry.media_sources)

    has_tvdb = entry.chosen['tvdb'] is not None
    put('thetvdb_season', entry.season if has_tvdb else None, entry.season_sources)
    episodes, episode_source = first_field(recs, 'episodes')
    if entry.media_type == 'MOVIE' and not episodes:
        episodes, episode_source = 1, 'movie'
    anime_eps, global_eps = episode_columns(entry.range, episodes, absolute and has_tvdb)
    sources = (entry.range_source,) if entry.range else (episode_source,) if episode_source else ()
    put('anime_media_episodes', anime_eps, sources)
    put('global_media_episodes', global_eps, sources)
    return Row({column: values.get(column) for column in COLUMNS}, prov)


def assign_parts(entries: dict[int, Entry], rows: dict[int, Row]) -> None:
    groups = defaultdict(list)
    for mal, entry in entries.items():
        tvdb = entry.chosen['tvdb']
        if tvdb is not None:
            groups[(tvdb.value, entry.season)].append(entry)
    for members in groups.values():
        members.sort(key=lambda e: (e.range.target_start if e.range else 1, e.year() or 9999, e.mal_id))
        for position, entry in enumerate(members, 1):
            rows[entry.mal_id].values['thetvdb_part'] = position
            rows[entry.mal_id].provenance['thetvdb_part'] = entry.chosen['tvdb'].sources


# ---------- reporting ----------

def examples(items) -> str:
    return ', '.join(items[:MAX_EXAMPLES]) + (', ...' if len(items) > MAX_EXAMPLES else '')


def report(label: str, key: str, items: list[str], what: str, findings: list) -> None:
    if items:
        findings.append(Finding(f'merge.{label}.{key}', f'{key}: {len(items)} {what}, e.g. {examples(items)}'))


def vote_findings(entries: dict[int, Entry], findings: list) -> None:
    singles = {}
    for key in ID_KEYS:
        ties = []
        count = 0
        for mal, entry in sorted(entries.items()):
            found = entry.candidates[key]
            if key in entry.fixes or not found:
                continue
            if len(found) > 1 and found[0].votes == found[1].votes:
                ties.append(f'MAL {mal} ({found[0].value} vs {found[1].value})')
            if len(found) == 1 and len(found[0].sources) == 1:
                count += 1
        report('ties', key, ties, 'ties settled by source rank', findings)
        if count:
            singles[key] = count
    if singles:
        counts = ', '.join(f'{key} {n}' for key, n in singles.items())
        findings.append(Finding('merge.single_source', f'IDs from a single source: {counts}'))


def unique_findings(losses: dict, findings: list) -> None:
    for key, lost in losses.items():
        items = [f'MAL {mal} lost {value} to MAL {winner}' for mal, value, winner in sorted(lost)]
        report('unique_loser', key, items, 'rows lost a shared ID', findings)


# ---------- main ----------

def merge(sources: dict[str, SourceData], overrides: dict, absolute_ids: set[int]) -> MergeResult:
    fixes = parse_overrides(overrides)
    by_mal = defaultdict(dict)
    for name, data in sources.items():
        for mal_id, record in data.records.items():
            by_mal[mal_id][name] = record

    entries, untitled = {}, []
    for mal_id in sorted(by_mal):
        entry = Entry(mal_id, by_mal[mal_id], fixes.get(mal_id, {}))
        if not entry.claimed_by():
            continue
        if not pick_title(entry.recs, entry.fixes)[0]:
            untitled.append(mal_id)
            continue
        entries[mal_id] = entry

    for entry in entries.values():
        build_candidates(entry)
        pick_media_type(entry)
        choose_season(entry, absolute_ids)
    losses = {key: resolve_unique(entries, key) for key in UNIQUE_KEYS}

    rows = {mal: fill_row(entry, mal in absolute_ids) for mal, entry in sorted(entries.items())}
    assign_parts(entries, rows)

    findings = []
    if untitled:
        findings.append(Finding('merge.no_title', f'{len(untitled)} claimed MAL IDs left out for lack of a title, '
                                                  f'e.g. {examples([str(m) for m in untitled])}'))
    unused = sorted(mal for mal in fixes if mal not in entries)
    if unused:
        findings.append(Finding('merge.override_unused', f'overrides for MAL IDs without a row: {unused}'))
    vote_findings(entries, findings)
    unique_findings(losses, findings)
    return MergeResult(rows, findings)


def pick_media_type(entry: Entry) -> None:
    if 'media_type' in entry.fixes:
        entry.media_type, entry.media_sources = entry.fixes['media_type'], FORCED
    else:
        value, source = first_field(entry.recs, 'media_type')
        entry.media_type, entry.media_sources = value, ((source,) if source else ())
