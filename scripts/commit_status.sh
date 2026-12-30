#!/usr/bin/env bash
# Commits a short status file once a week. GitHub stops scheduled workflows in repos with no commits for 60 days.
set -euo pipefail
recent="$(git log -1 --since='6 days ago' --format=%h -- STATUS.md)"
if [ -n "$recent" ]; then exit 0; fi
{
    echo '# Status'
    echo
    echo "Last weekly check: $(date -u +%F). See the latest release for the full report."
} > STATUS.md
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git add STATUS.md
if git diff --cached --quiet; then exit 0; fi
git commit -qm 'Update weekly status'
git push -q
