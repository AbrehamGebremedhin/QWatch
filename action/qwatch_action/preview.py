"""Resolve the URL a PR check should test against: an explicit input wins, then a template with
{repo}/{pr}/{sha} substitution, then GitHub's own deployment_status signal. Without one of these,
PR testing has nothing to point at (docs/IMPL-3-PHASED-PLAN.md, Stage 2)."""


class NoPreviewUrlError(Exception):
    pass


def resolve(target_url="", template="", repo="", pr_number="", sha="", deployment_url_fn=None):
    """deployment_url_fn, if given, is called with no arguments and returns a URL or "" — injected
    so the caller only pays for the (possibly slow, network-polling) deployment lookup when
    neither of the two cheaper options applies."""
    if target_url:
        return target_url
    if template:
        return template.format(repo=repo, pr=pr_number, sha=sha)
    if deployment_url_fn:
        url = deployment_url_fn()
        if url:
            return url
    raise NoPreviewUrlError(
        "no target URL to test: set 'target-url' or 'target-url-template', or trigger this "
        "workflow on deployment_status")
