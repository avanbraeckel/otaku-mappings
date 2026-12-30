"""Episode range columns: which TVDB range a MAL entry covers and how to write it."""
from mappings.model import EpisodeRange


# TVDB season 0 lists specials in its own order, so an OVA can be "episode 3" there. Otaku searches
# those entries by their own title, where the episode is 1, so season 0 keeps plain '1 - N' numbers.
SPECIALS = 0


def format_range(start: int, end: int) -> str:
    return f'{start} - {end}'


def _width(rng: EpisodeRange) -> float:
    return float('inf') if rng.end is None else rng.end - rng.start


def _preference(rng: EpisodeRange) -> tuple:
    # Widest range first, then the earliest target episode, then the lowest season
    return (-_width(rng), rng.target_start, rng.season)


def pick_range(ranges, tvdb_id: int | None, season: int | None = None) -> EpisodeRange | None:
    """The TVDB range of `tvdb_id` (and `season`, if given) that covers the most MAL episodes."""
    if tvdb_id is None:
        return None
    found = [r for r in ranges
             if r.provider == 'tvdb' and r.series_id == tvdb_id and (season is None or r.season == season)]
    if season is None:
        # Without a known season, prefer real seasons over specials (season 0)
        regular = [r for r in found if r.season > 0]
        found = regular or found
    return min(found, key=_preference) if found else None


def _from_range(rng: EpisodeRange, episodes: int | None) -> tuple[int, int] | None:
    """MAL start, end and the TVDB start, with the open ends of airing shows filled in."""
    end = rng.end
    if end is None:
        if not episodes or episodes < rng.start:
            return None
        end = episodes
    return rng.start, end


def episode_columns(rng: EpisodeRange | None, episodes: int | None,
                    absolute: bool = False) -> tuple[str | None, str | None]:
    """(anime_media_episodes, global_media_episodes) as '1 - 12' and '15 - 26'."""
    if rng is not None and rng.season == SPECIALS:
        rng = None
    if rng is None or absolute:
        if not episodes:
            return None, None
        plain = format_range(1, episodes)
        return plain, plain
    span = _from_range(rng, episodes)
    if span is None:
        return None, None
    start, end = span
    target_end = rng.target_end if rng.end is not None and rng.target_end is not None \
        else rng.target_start + (end - start)
    return format_range(start, end), format_range(rng.target_start, target_end)
