"""Runs the release and alert scripts against a fake gh and curl that log their arguments."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which('jq') is None, reason='the scripts need jq')

SCRIPTS = Path(__file__).parent.parent / 'scripts'
# FAIL_GH lists "word word" pairs that exit 1, like "release list". RELEASES_JSON is run through the --jq filter.
FAKE_GH = '''#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
case ",$FAIL_GH," in *",$1 $2,"*) echo "gh: boom" >&2; exit 1 ;; esac
jq_filter() {
    while [ $# -gt 0 ]; do if [ "$1" = --jq ]; then printf '%s' "$2"; fi; shift; done
}
case "$1 $2" in
    "issue list")
        label=""
        while [ $# -gt 0 ]; do if [ "$1" = --label ]; then label="$2"; fi; shift; done
        case "$label" in
            build-failure) printf '%s' "$OPEN_ISSUE" ;;
            needs-attention) printf '%s' "$OPEN_ATTENTION" ;;
        esac ;;
    "release list")
        if [ -n "$RELEASES_JSON" ]; then jq -r "$(jq_filter "$@")" <<< "$RELEASES_JSON"; else printf '%s' "$RELEASES"; fi ;;
    "release download")
        if [ -z "$NO_DB" ]; then echo db > previous/anime_mappings.db; fi
        echo '{"cached": 1}' > previous/tmdb_cache.json ;;
    "api --paginate") printf '%s' "$TAGS" ;;
esac
'''
# Serves the files from dist/ like a release would, unless told to fail or to serve a damaged db.
FAKE_CURL = '''#!/usr/bin/env bash
echo "curl $*" >> "$GH_LOG"
if [ -n "$CURL_FAIL" ]; then exit 22; fi
out=""; url=""
while [ $# -gt 0 ]; do if [ "$1" = -o ]; then out="$2"; shift; fi; url="$1"; shift; done
cp "dist/$(basename "$url")" "$out"
if [ -n "$CURL_DAMAGED" ] && [ "$(basename "$url")" = anime_mappings.db ]; then echo damaged >> "$out"; fi
if [ -n "$CURL_OTHER_VERSION" ] && [ "$(basename "$url")" = version.json ]; then echo >> "$out"; fi
'''


@pytest.fixture
def run(tmp_path):
    for name, text in (('gh', FAKE_GH), ('curl', FAKE_CURL)):
        fake = tmp_path / 'bin' / name
        fake.parent.mkdir(exist_ok=True)
        fake.write_text(text)
        fake.chmod(0o755)
    log = tmp_path / 'gh.log'
    log.touch()

    def _run(script, *args, check=True, **env):
        result = subprocess.run(
            [SCRIPTS / script, *args], cwd=tmp_path, text=True, capture_output=True, check=False,
            env={**os.environ, 'PATH': f'{tmp_path / "bin"}:{os.environ["PATH"]}', 'GH_LOG': str(log),
                 'OPEN_ISSUE': '', 'OPEN_ATTENTION': '', 'RELEASES': '', 'RELEASES_JSON': '', 'TAGS': '',
                 'FAIL_GH': '', 'NO_DB': '', 'CURL_FAIL': '', 'CURL_DAMAGED': '',
                 'CURL_OTHER_VERSION': '',
                 'GITHUB_SERVER_URL': 'https://github.com', 'GITHUB_REPOSITORY': 'o/r',
                 'GITHUB_REPOSITORY_OWNER': 'o', 'GITHUB_RUN_ID': '1', **env})
        if check:
            assert result.returncode == 0, result.stderr
        return result.stdout.strip(), log.read_text(), result
    return _run


def today():
    return subprocess.run(['date', '-u', '+%F'], text=True, capture_output=True).stdout.strip()


# alert.sh

def test_first_failure_opens_an_assigned_issue(run):
    _, calls, _ = run('alert.sh', 'failing')
    assert 'issue create' in calls and '--assignee o' in calls and '--label build-failure' in calls


def test_repeat_failure_comments_instead(run):
    _, calls, _ = run('alert.sh', 'failing', OPEN_ISSUE='7')
    assert 'issue comment 7' in calls and 'issue create' not in calls


def test_healthy_closes_the_open_issue(run):
    assert 'issue close 7' in run('alert.sh', 'healthy', OPEN_ISSUE='7')[1]


def test_healthy_without_an_issue_does_nothing(run):
    assert 'close' not in run('alert.sh', 'healthy')[1]


def test_attention_opens_one_issue_with_its_label(run):
    _, calls, _ = run('alert.sh', 'healthy', 'true')
    assert 'issue create' in calls and '--label needs-attention' in calls


def test_attention_is_not_repeated_while_open(run):
    _, calls, _ = run('alert.sh', 'healthy', 'true', OPEN_ATTENTION='9')
    assert 'issue create' not in calls and 'comment' not in calls and 'close' not in calls


def test_attention_gone_closes_its_issue_only(run):
    _, calls, _ = run('alert.sh', 'healthy', 'false', OPEN_ATTENTION='9')
    assert 'issue close 9' in calls


def test_attention_does_not_keep_the_failure_issue_open(run):
    _, calls, _ = run('alert.sh', 'healthy', 'true', OPEN_ISSUE='7')
    assert 'issue close 7' in calls and 'issue create' in calls


def test_report_goes_into_the_issue(run, tmp_path):
    (tmp_path / 'dist').mkdir()
    (tmp_path / 'dist/report.md').write_text('REPORT TEXT')
    _, calls, _ = run('alert.sh', 'failing')
    body = calls.split('--body-file ')[1].split()[0]
    assert 'REPORT TEXT' in Path(body).read_text()


@pytest.mark.parametrize('args,fails', [
    (('failing',), 'issue list'),
    (('failing',), 'issue create'),
    (('failing',), 'label create'),
    (('healthy', 'false'), 'issue list'),
    (('healthy', 'true'), 'issue list'),
])
def test_alert_fails_when_gh_fails(run, args, fails):
    assert run('alert.sh', *args, check=False, FAIL_GH=fails)[2].returncode != 0


def test_alert_close_failure_is_not_hidden(run):
    assert run('alert.sh', 'healthy', check=False, OPEN_ISSUE='7', FAIL_GH='issue close')[2].returncode != 0


# next_tag.sh

def test_tag_is_today(run):
    assert run('next_tag.sh')[0] == today()


def test_tag_counts_up_on_the_same_day(run):
    assert run('next_tag.sh', RELEASES=f'{today()}\n{today()}.2')[0] == f'{today()}.3'


def test_tag_skips_a_tag_without_a_release(run):
    assert run('next_tag.sh', TAGS=f'refs/tags/{today()}')[0] == f'{today()}.2'


def test_tag_stops_when_gh_fails(run):
    assert run('next_tag.sh', check=False, FAIL_GH='release list')[2].returncode != 0
    assert run('next_tag.sh', check=False, FAIL_GH='api --paginate')[2].returncode != 0


# get_previous.sh

def test_no_previous_release(run, tmp_path):
    run('get_previous.sh')
    assert not (tmp_path / 'previous/anime_mappings.db').exists()


def test_drafts_are_left_out(run):
    assert '--exclude-drafts' in run('get_previous.sh')[1]


def test_previous_is_the_latest_not_the_newest(run):
    # after a rollback the newest release is the bad one
    _, calls, _ = run('get_previous.sh', RELEASES_JSON=release_list(5, latest=2))
    assert 'release download 2026-01-03 ' in calls


def test_previous_release_restores_a_lost_cache(run, tmp_path):
    run('get_previous.sh', RELEASES='2026-01-01')
    assert (tmp_path / 'work/tmdb_cache.json').read_text() == '{"cached": 1}\n'


def test_previous_release_keeps_a_newer_cache(run, tmp_path):
    (tmp_path / 'work').mkdir()
    (tmp_path / 'work/tmdb_cache.json').write_text('newer')
    run('get_previous.sh', RELEASES='2026-01-01')
    assert (tmp_path / 'work/tmdb_cache.json').read_text() == 'newer'


def test_failing_release_list_is_not_taken_for_no_release(run):
    assert run('get_previous.sh', check=False, FAIL_GH='release list')[2].returncode != 0


def test_failing_download_fails(run):
    assert run('get_previous.sh', check=False, RELEASES='2026-01-01', FAIL_GH='release download')[2].returncode != 0


def test_release_without_a_db_fails(run):
    assert run('get_previous.sh', check=False, RELEASES='2026-01-01', NO_DB='1')[2].returncode != 0


# publish.sh

def release_list(count, latest=0):
    """Releases newest first by publishedAt, but all with the same createdAt like real ones can be."""
    import json
    return json.dumps([
        {'tagName': f'2026-01-{count - i:02d}', 'publishedAt': f'2026-01-{count - i:02d}T04:00:00Z',
         'createdAt': '2026-01-01T00:00:00Z', 'isLatest': i == latest} for i in range(count)])


@pytest.fixture
def dist(tmp_path):
    (tmp_path / 'dist').mkdir()
    (tmp_path / 'work').mkdir()
    (tmp_path / 'dist/anime_mappings.db').write_text('the db')
    sha = subprocess.run(['sha256sum', str(tmp_path / 'dist/anime_mappings.db')],
                         text=True, capture_output=True).stdout.split()[0]
    (tmp_path / 'dist/version.json').write_text(f'{{"sha256": "{sha}"}}')
    (tmp_path / 'dist/report.md').write_text('report')
    return tmp_path


def deleted(calls):
    return [line.split()[2] for line in calls.splitlines() if line.startswith('release delete')]


def test_publish_creates_the_release_and_checks_it(run, dist):
    _, calls, _ = run('publish.sh', '2026-02-01')
    assert 'release create 2026-02-01' in calls and calls.count('curl ') == 2


def test_publish_prunes_the_oldest_beyond_sixty(run, dist):
    _, calls, _ = run('publish.sh', '2026-02-01', RELEASES_JSON=release_list(63))
    assert sorted(deleted(calls)) == ['2026-01-01', '2026-01-02', '2026-01-03']


def test_publish_prunes_by_published_date_not_created_date(run, dist):
    _, calls, _ = run('publish.sh', '2026-02-01', RELEASES_JSON=release_list(61))
    assert deleted(calls) == ['2026-01-01']


def test_publish_never_deletes_the_latest(run, dist):
    # the latest is the oldest one here, which only happens if something went wrong
    _, calls, _ = run('publish.sh', '2026-02-01', RELEASES_JSON=release_list(61, latest=60))
    assert deleted(calls) == []


def test_publish_does_not_prune_within_the_limit(run, dist):
    assert deleted(run('publish.sh', '2026-02-01', RELEASES_JSON=release_list(60))[1]) == []


@pytest.mark.parametrize('env', [{'CURL_FAIL': '1'}, {'CURL_DAMAGED': '1'}, {'CURL_OTHER_VERSION': '1'}])
def test_failed_check_deletes_the_new_release(run, dist, env):
    out = run('publish.sh', '2026-02-01', check=False, RELEASES_JSON=release_list(70), **env)
    assert out[2].returncode != 0
    assert deleted(out[1]) == ['2026-02-01'] and '--cleanup-tag' in out[1]


def test_failed_create_fails_before_anything_else(run, dist):
    out = run('publish.sh', '2026-02-01', check=False, FAIL_GH='release create')
    assert out[2].returncode != 0 and 'curl' not in out[1] and deleted(out[1]) == []


def test_failed_prune_listing_warns_but_keeps_the_release(run, dist):
    out = run('publish.sh', '2026-02-01', FAIL_GH='release list')
    assert '::warning::' in out[2].stdout and deleted(out[1]) == []


def test_failed_prune_delete_warns_and_goes_on(run, dist):
    out = run('publish.sh', '2026-02-01', RELEASES_JSON=release_list(62), FAIL_GH='release delete')
    assert out[2].stdout.count('::warning::') == 2


# commit_status.sh

def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, text=True, capture_output=True, check=True).stdout.strip()


def test_status_commits_once_a_week(tmp_path):
    remote, work = tmp_path / 'remote.git', tmp_path / 'clone'
    git(tmp_path, 'init', '-q', '--bare', '-b', 'main', str(remote))
    git(tmp_path, 'clone', '-q', str(remote), str(work))
    for key, value in (('user.name', 't'), ('user.email', 't@example.com')):
        git(work, 'config', key, value)
    (work / 'README.md').write_text('hi')
    git(work, 'add', 'README.md')
    git(work, 'commit', '-qm', 'first')
    git(work, 'push', '-q', '-u', 'origin', 'HEAD')

    def commit_status():
        return subprocess.run([SCRIPTS / 'commit_status.sh'], cwd=work, text=True, capture_output=True, check=True)

    commit_status()
    assert git(work, 'rev-list', '--count', 'HEAD') == '2'
    assert git(remote, 'rev-list', '--count', 'main') == '2'
    assert 'Last weekly check' in (work / 'STATUS.md').read_text()
    commit_status()
    assert git(work, 'rev-list', '--count', 'HEAD') == '2'
    assert git(remote, 'rev-list', '--count', 'main') == '2'


def test_status_fails_when_the_push_fails(tmp_path):
    work = tmp_path / 'clone'
    git(tmp_path, 'init', '-q', str(work))
    (work / 'README.md').write_text('hi')
    git(work, 'add', 'README.md')
    git(work, '-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-qm', 'first')
    # no remote, so the push has to fail loudly
    result = subprocess.run([SCRIPTS / 'commit_status.sh'], cwd=work, text=True, capture_output=True)
    assert result.returncode != 0
