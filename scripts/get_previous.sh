#!/usr/bin/env bash
# Fetches the last published files, so the build can compare with them.
set -euo pipefail
mkdir -p previous work
# The one marked latest is what users have. After a rollback that is not the newest.
# Own line on purpose: inside [ -z "$(...)" ] a failing gh would look like "no release yet"
latest="$(gh release list --exclude-drafts --limit 200 --json tagName,isLatest --jq '.[] | select(.isLatest) | .tagName')"
if [ -z "$latest" ]; then
    echo "No release yet"
    exit 0
fi
gh release download "$latest" --dir previous --clobber --pattern anime_mappings.db --pattern tmdb_cache.json
if [ ! -f previous/anime_mappings.db ]; then
    echo "Release $latest has no anime_mappings.db" >&2
    exit 1
fi
# The Actions cache can expire, the copy in the release does not
if [ ! -f work/tmdb_cache.json ] && [ -f previous/tmdb_cache.json ]; then
    cp previous/tmdb_cache.json work/
fi
