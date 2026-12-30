"""Data types shared by every stage of the build."""
from dataclasses import dataclass, field

SCHEMA_VERSION = 1

# IDs a source can claim for a MAL ID. TMDB numbers shows and movies separately.
ID_KEYS = ('anilist', 'kitsu', 'anidb', 'simkl', 'tvdb', 'tmdb_show', 'tmdb_movie', 'imdb', 'trakt')

# Otaku looks shows up by these, so each value may belong to one MAL ID only.
UNIQUE_KEYS = ('anilist', 'kitsu', 'anidb', 'simkl')

MEDIA_TYPES = ('TV', 'MOVIE', 'OVA', 'ONA', 'SPECIAL', 'UNKNOWN')
STATUSES = ('FINISHED', 'ONGOING', 'UPCOMING', 'UNKNOWN')

# Column order of the published `anime` table. Installed versions of Otaku rely on these names.
COLUMNS = (
    'mal_id', 'mal_dub_id', 'anilist_id', 'kitsu_id', 'anidb_id', 'simkl_id',
    'thetvdb_id', 'themoviedb_id', 'imdb_id', 'trakt_id', 'mal_title', 'mal_picture',
    'thetvdb_season', 'thetvdb_part', 'duration', 'score', 'status',
    'anime_media_type', 'global_media_type', 'anime_media_episodes', 'global_media_episodes',
)


@dataclass(frozen=True)
class EpisodeRange:
    """MAL episodes `start`-`end` are episodes `target_start`-`target_end` of a TVDB or TMDB season.

    `end` and `target_end` are None while a show is still airing.
    """
    provider: str  # 'tvdb' or 'tmdb_show'
    series_id: int
    season: int
    start: int
    end: int | None
    target_start: int
    target_end: int | None


@dataclass
class Record:
    """What one source says about one MAL ID. Anything it does not know stays empty."""
    mal_id: int
    ids: dict[str, int | str] = field(default_factory=dict)  # ID_KEYS; imdb is a 'tt...' string
    title: str | None = None
    synonyms: tuple[str, ...] = ()
    picture: str | None = None  # path below cdn.myanimelist.net/images/anime/, like '1015/138006.jpg'
    media_type: str | None = None  # MEDIA_TYPES
    status: str | None = None  # STATUSES
    year: int | None = None
    episodes: int | None = None
    duration: int | None = None  # seconds per episode
    score: float | None = None
    tvdb_season: int | None = None
    dubbed: bool = False
    ranges: tuple[EpisodeRange, ...] = ()


@dataclass
class SourceData:
    """Everything read from one source."""
    name: str
    as_of: str | None  # ISO date the source says it was generated
    records: dict[int, Record]
    from_cache: bool = False  # the download failed and the last good copy was used


@dataclass
class Row:
    """One row of the published table, plus where its IDs came from."""
    values: dict[str, int | float | str | None]  # keyed by COLUMNS
    provenance: dict[str, tuple[str, ...]] = field(default_factory=dict)  # column -> source names


@dataclass
class Finding:
    """Something the report or a gate wants to say.

    `blocking` stops the release. `attention` still publishes, but opens an issue for the owner.
    """
    check: str
    message: str
    blocking: bool = False
    attention: bool = False


@dataclass
class MergeResult:
    rows: dict[int, Row]
    findings: list[Finding] = field(default_factory=list)
