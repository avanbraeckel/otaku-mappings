"""Title helpers shared by the TMDB search and the prequel ID inheritance."""
import re
import unicodedata

# Only clear season words count. A bare trailing number or roman numeral is too easy to confuse.
SEASON_MARKERS = re.compile(
    r'(?:[\s:\-]+(?:the\s+)?(?:'
    r'\d+(?:st|nd|rd|th)\s+season|season\s+\d+|final\s+season|part\s+\d+|cour\s+\d+|s\d+'
    r')|\s*第?\s*(?:\d+|[一二三四五六七八九十])\s*期(?:\s*(?:前|後|后)半)?)\s*$',
    re.IGNORECASE,
)


def normalise(text: str) -> str:
    text = unicodedata.normalize('NFKC', text).casefold()
    return ' '.join(''.join(c if c.isalnum() else ' ' for c in text).split())


def strip_season_marker(title: str, allow_first: bool = False) -> str | None:
    """'X 2nd Season' -> 'X'. None when there is no clear marker or too little is left.

    A marker for season 1 does not count unless `allow_first`: 'X 1st Season' is the start, not a sequel.
    """
    text = unicodedata.normalize('NFKC', title)
    match = SEASON_MARKERS.search(text)
    if not match or (not allow_first and re.fullmatch(r'\D*1\D*', match.group())):
        return None
    stripped = text[:match.start()].strip(' :-')
    return stripped if len(normalise(stripped)) >= 3 else None
