#!/usr/bin/env bash
# alert.sh failing: open a build-failure issue, or comment on the open one.
# alert.sh healthy [true|false]: close it, and handle the needs-attention issue (true = open once, false = close).
set -euo pipefail
run="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"

open_issue() { gh issue list --label "$1" --state open --limit 1 --json number --jq '.[].number'; }

report_body() {
    local body
    body="$(mktemp)"
    {
        echo "$1"
        echo
        echo "Run: $run"
        echo
        if [ -f dist/report.md ]; then head -c 50000 dist/report.md; else echo "(no report was saved, see the run)"; fi
    } > "$body"
    echo "$body"
}

create_issue() { # label title color body-file
    gh label create "$1" --color "$3" --force
    gh issue create --title "$2" --label "$1" --assignee "$GITHUB_REPOSITORY_OWNER" --body-file "$4"
}

if [ "$1" = failing ]; then
    open="$(open_issue build-failure)"
    body="$(report_body "The mappings build did not finish cleanly. Otaku keeps using the last release that passed every check.")"
    if [ -n "$open" ]; then
        gh issue comment "$open" --body-file "$body"
    else
        create_issue build-failure 'Mappings build failed' B60205 "$body"
    fi
    exit 0
fi

open="$(open_issue build-failure)"
if [ -n "$open" ]; then gh issue close "$open" --comment "Healthy again: $run"; fi

open="$(open_issue needs-attention)"
if [ "${2:-false}" = true ]; then
    # Once is enough, no daily comments while it stays open
    if [ -z "$open" ]; then
        body="$(report_body "The build published, but something needs a look (see the report below). Otaku is not affected yet.")"
        create_issue needs-attention 'Mappings need attention' FBCA04 "$body"
    fi
elif [ -n "$open" ]; then
    gh issue close "$open" --comment "Nothing needs attention anymore: $run"
fi
