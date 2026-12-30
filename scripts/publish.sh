#!/usr/bin/env bash
# Publishes dist/ as a release, checks it as a user would, then drops very old releases.
# If the check fails the release is deleted again, so the previous one is the latest once more.
set -euo pipefail
tag="$1"; keep=60
if [ ! -f work/tmdb_cache.json ]; then echo '{}' > work/tmdb_cache.json; fi
gh release create "$tag" --title "$tag" --notes-file dist/report.md --latest \
    dist/anime_mappings.db dist/version.json work/tmdb_cache.json

# Chained with &&, because bash ignores set -e in a function called from an if
check_release() {
    local check base
    base="https://github.com/$GITHUB_REPOSITORY/releases"
    check="$(mktemp -d)" &&
        curl -fsSL --retry 5 --retry-all-errors -o "$check/version.json" "$base/download/$tag/version.json" &&
        curl -fsSL --retry 5 --retry-all-errors -o "$check/anime_mappings.db" "$base/download/$tag/anime_mappings.db" &&
        cmp dist/version.json "$check/version.json" &&
        echo "$(jq -r .sha256 "$check/version.json")  $check/anime_mappings.db" | sha256sum -c -
}
if ! check_release; then
    echo "Check of release $tag failed, deleting it" >&2
    gh release delete "$tag" --yes --cleanup-tag
    exit 1
fi

# Pruning is housekeeping: a failure here warns, it doesn't undo a good release
if ! old="$(gh release list --limit 200 --json tagName,publishedAt,isLatest --jq \
    "sort_by(.publishedAt) | reverse | .[$keep:] | map(select(.isLatest | not) | .tagName) | .[]")"; then
    echo "::warning::Could not list releases to prune"
    exit 0
fi
while read -r old_tag; do
    if [ -z "$old_tag" ] || [ "$old_tag" = "$tag" ]; then continue; fi
    gh release delete "$old_tag" --yes --cleanup-tag || echo "::warning::Could not delete $old_tag"
done <<< "$old"
