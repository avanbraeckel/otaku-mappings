#!/usr/bin/env bash
# Prints today's date, or date.N when today already has a release, a draft or a tag.
set -euo pipefail
today="$(date -u +%F)"
# Separate lines, so a failing gh stops the script instead of looking like "nothing taken"
releases="$(gh release list --limit 100 --json tagName --jq '.[].tagName')"
refs="$(gh api --paginate "repos/{owner}/{repo}/git/matching-refs/tags/$today" --jq '.[].ref')"
taken="$releases"$'\n'"${refs//refs\/tags\//}"
tag="$today"; n=1
while grep -qxF "$tag" <<< "$taken"; do n=$((n + 1)); tag="$today.$n"; done
echo "$tag"
