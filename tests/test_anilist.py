from mappings.anilist import PAGE_DELAY, Reply, fetch_links, lookup_ids

PLAN = (('RELEASING', 100), ('NOT_YET_RELEASED', 50), (None, 50))


def page(pairs, more=False) -> Reply:
    media = [{'id': a, 'idMal': m} for m, a in pairs]
    return Reply(200, {'data': {'Page': {'pageInfo': {'hasNextPage': more}, 'media': media}}})


class FakeAniList:
    """Answers each (status, page) request from a script and records what was asked."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, payload):
        self.calls.append(payload['variables'])
        return self.replies.pop(0)


def run(replies, plan=PLAN, **kwargs):
    http, sleeps = FakeAniList(replies), []
    result = fetch_links(http, sleeps.append, plan, **kwargs)
    return result, http, sleeps


def test_collects_every_plan_step_and_every_anilist_id():
    replies = [page([(1, 10), (2, 20)], more=True), page([(3, 30)]), page([(2, 99), (4, 40)]), page([(5, 50)])]
    result, http, sleeps = run(replies, (('RELEASING', 100), ('NOT_YET_RELEASED', 50), (None, 50)))
    assert result == {1: {10}, 2: {20, 99}, 3: {30}, 4: {40}, 5: {50}}
    assert [(c.get('status'), c['page']) for c in http.calls] == [
        ('RELEASING', 1), ('RELEASING', 2), ('NOT_YET_RELEASED', 1), (None, 1)]


def test_requests_are_spaced_out():
    _, _, sleeps = run([page([(1, 10)], more=True), page([(2, 20)]), page([(3, 30)]), page([(4, 40)])])
    assert sleeps and all(s >= PAGE_DELAY for s in sleeps)
    assert len(sleeps) == 3


def test_stops_at_the_limit_of_each_step():
    plan = (('RELEASING', 2),)
    result, http, _ = run([page([(1, 10), (2, 20)], more=True)], plan)
    assert result == {1: {10}, 2: {20}} and len(http.calls) == 1


def test_shows_without_a_mal_id_are_skipped():
    media = {'data': {'Page': {'pageInfo': {'hasNextPage': False}, 'media': [{'id': 7, 'idMal': None}, {'id': 8, 'idMal': 80}]}}}
    result, _, _ = run([Reply(200, media)], (('RELEASING', 50),))
    assert result == {80: {8}}


def test_honours_retry_after():
    replies = [Reply(429, None, 17.0), page([(1, 10)])]
    result, _, sleeps = run(replies, (('RELEASING', 50),))
    assert result == {1: {10}} and sleeps == [17.0]


def test_gives_up_when_asked_to_wait_too_long():
    result, http, sleeps = run([Reply(429, None, 600.0)], (('RELEASING', 50),), max_wait=120)
    assert result is None and sleeps == [] and len(http.calls) == 1


def test_gives_up_after_repeated_failures():
    result, http, _ = run([Reply(500), Reply(0), Reply(503)], (('RELEASING', 50),), tries=3)
    assert result is None and len(http.calls) == 3


def test_recovers_from_one_server_error():
    result, _, sleeps = run([Reply(502), page([(1, 10)])], (('RELEASING', 50),))
    assert result == {1: {10}} and len(sleeps) == 1


def test_bad_request_is_not_retried():
    result, http, _ = run([Reply(400, {'errors': []})], (('RELEASING', 50),))
    assert result is None and len(http.calls) == 1


def test_graphql_errors_count_as_failure():
    result, _, _ = run([Reply(200, {'errors': [{'message': 'x'}], 'data': None})] * 3, (('RELEASING', 50),))
    assert result is None


def test_failure_in_a_later_step_discards_everything():
    result, _, _ = run([page([(1, 10)]), Reply(400)], (('RELEASING', 50), (None, 50)))
    assert result is None


def test_a_missing_status_is_left_out_of_the_request():
    _, http, _ = run([page([(1, 10)])], ((None, 50),))
    assert 'status' not in http.calls[0] and http.calls[0]['page'] == 1


def test_malformed_pages_give_none_instead_of_crashing():
    for body in ({'pageInfo': {'hasNextPage': False}, 'media': None}, {'media': []}, {'pageInfo': {}, 'media': [None]}):
        result, _, _ = run([Reply(200, {'data': {'Page': body}})] * 3, (('RELEASING', 50),))
        assert result is None


def lookup(replies, ids):
    http, sleeps = FakeAniList(replies), []
    return lookup_ids(ids, http, sleeps.append), http, sleeps


def test_lookup_returns_every_entry_of_a_mal_id():
    result, http, _ = lookup([page([(7, 70), (7, 71), (8, 80)])], [8, 7])
    assert result == {7: {70, 71}, 8: {80}}
    assert http.calls[0]['ids'] == [7, 8]


def test_lookup_batches_of_fifty_and_follows_pages():
    ids = list(range(1, 121))
    replies = [page([(1, 10)]), page([(51, 510)], more=True), page([(52, 520)]), page([(101, 1010)])]
    result, http, sleeps = lookup(replies, ids)
    assert [len(c['ids']) for c in http.calls] == [50, 50, 50, 20]
    assert [c['page'] for c in http.calls] == [1, 1, 2, 1]
    assert result == {1: {10}, 51: {510}, 52: {520}, 101: {1010}}
    assert all(s >= PAGE_DELAY for s in sleeps)


def test_lookup_gives_none_when_anilist_fails():
    result, _, _ = lookup([Reply(400)], [1])
    assert result is None
