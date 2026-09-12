from qwatch_action import github_api


class FakeRequest:
    """Scripted transport: records every call, and returns whatever the test queued for that
    (method, url-prefix) pair — same shape as the engine's own FakeClient for the LLM."""

    def __init__(self, responses):
        self.responses = list(responses)  # [(method, url_substr, response), ...]
        self.calls = []

    def __call__(self, method, url, token, body=None):
        self.calls.append((method, url, token, body))
        for i, (m, sub, resp) in enumerate(self.responses):
            if m == method and sub in url:
                del self.responses[i]
                return resp
        raise AssertionError(f"unscripted request: {method} {url}")


def test_is_fork_pr_true_when_head_and_base_repos_differ():
    event = {"pull_request": {"head": {"repo": {"full_name": "someone/fork"}},
                              "base": {"repo": {"full_name": "acme/site"}}}}
    assert github_api.is_fork_pr(event) is True


def test_is_fork_pr_false_for_a_branch_on_the_same_repo():
    event = {"pull_request": {"head": {"repo": {"full_name": "acme/site"}},
                              "base": {"repo": {"full_name": "acme/site"}}}}
    assert github_api.is_fork_pr(event) is False


def test_is_fork_pr_false_when_not_a_pull_request_event():
    assert github_api.is_fork_pr({}) is False


def test_upsert_check_run_creates_when_none_exists():
    req = FakeRequest([
        ("GET", "/check-runs?check_name=QWatch", {"check_runs": []}),
        ("POST", "/check-runs", {"id": 1}),
    ])
    github_api.upsert_check_run("o/r", "sha1", "tok", "QWatch", "completed",
                                conclusion="success", request=req)
    method, url, _, body = req.calls[-1]
    assert method == "POST" and body["head_sha"] == "sha1" and body["conclusion"] == "success"


def test_upsert_check_run_patches_an_existing_one():
    req = FakeRequest([
        ("GET", "/check-runs?check_name=QWatch", {"check_runs": [{"id": 99}]}),
        ("PATCH", "/check-runs/99", {"id": 99}),
    ])
    github_api.upsert_check_run("o/r", "sha1", "tok", "QWatch", "completed",
                                conclusion="failure", request=req)
    method, url, _, _ = req.calls[-1]
    assert method == "PATCH" and url.endswith("/check-runs/99")


def test_upsert_pr_comment_posts_when_no_marked_comment_exists():
    req = FakeRequest([
        ("GET", "/issues/7/comments", []),
        ("POST", "/issues/7/comments", {"id": 5}),
    ])
    github_api.upsert_pr_comment("o/r", "7", "tok", f"{github_api.MARKER}\nbody", request=req)
    method, url, _, _ = req.calls[-1]
    assert method == "POST" and url.endswith("/issues/7/comments")


def test_upsert_pr_comment_patches_the_previously_marked_comment_not_a_new_one():
    req = FakeRequest([
        ("GET", "/issues/7/comments", [{"id": 11, "body": f"old\n{github_api.MARKER}"}]),
        ("PATCH", "/comments/11", {"id": 11}),
    ])
    github_api.upsert_pr_comment("o/r", "7", "tok", f"{github_api.MARKER}\nnew", request=req)
    method, url, _, body = req.calls[-1]
    assert method == "PATCH" and url.endswith("/comments/11") and body["body"].endswith("new")


def test_upsert_pr_creates_when_no_open_pr_exists():
    req = FakeRequest([
        ("GET", "/pulls?head=o:qwatch/initial-plan", []),
        ("POST", "/pulls", {"html_url": "https://github.com/o/r/pull/9"}),
    ])
    url = github_api.upsert_pr("o/r", "qwatch/initial-plan", "main", "tok", "title", "body",
                               request=req)
    assert url == "https://github.com/o/r/pull/9"
    method, _, _, body = req.calls[-1]
    assert method == "POST" and body["head"] == "qwatch/initial-plan" and body["base"] == "main"


def test_upsert_pr_updates_the_existing_open_pr_not_a_duplicate():
    req = FakeRequest([
        ("GET", "/pulls?head=o:qwatch/initial-plan",
         [{"number": 3, "html_url": "https://github.com/o/r/pull/3"}]),
        ("PATCH", "/pulls/3", {}),
    ])
    url = github_api.upsert_pr("o/r", "qwatch/initial-plan", "main", "tok", "title", "body",
                               request=req)
    assert url == "https://github.com/o/r/pull/3"
    method, urlpath, _, _ = req.calls[-1]
    assert method == "PATCH" and urlpath.endswith("/pulls/3")


def test_latest_deployment_url_returns_the_successful_environment_url():
    req = FakeRequest([
        ("GET", "/deployments?ref=", [{"id": 1}]),
        ("GET", "/deployments/1/statuses", [{"state": "success", "environment_url": "https://x"}]),
    ])
    url = github_api.latest_deployment_url("o/r", "tok", "abc123", request=req,
                                           sleep=lambda s: None, now=lambda: 0)
    assert url == "https://x"


def test_latest_deployment_url_returns_empty_on_failure_status():
    req = FakeRequest([
        ("GET", "/deployments?ref=", [{"id": 1}]),
        ("GET", "/deployments/1/statuses", [{"state": "failure"}]),
    ])
    url = github_api.latest_deployment_url("o/r", "tok", "abc123", request=req,
                                           sleep=lambda s: None, now=lambda: 0)
    assert url == ""


def test_latest_deployment_url_times_out_rather_than_hanging_forever():
    calls = {"n": 0}

    def request(method, url, token, body=None):
        calls["n"] += 1
        return [] if "deployments?" in url else []

    clock = iter([0, 5, 400])  # first now() for deadline, then two polls past a 300s timeout
    url = github_api.latest_deployment_url("o/r", "tok", "abc123", timeout=300, request=request,
                                           sleep=lambda s: None, now=lambda: next(clock))
    assert url == ""
    assert calls["n"] >= 1
