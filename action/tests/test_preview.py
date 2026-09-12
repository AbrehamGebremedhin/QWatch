import pytest

from qwatch_action import preview


def test_explicit_target_url_wins():
    assert preview.resolve(target_url="https://explicit.example.com", template="https://{repo}",
                           deployment_url_fn=lambda: "https://dep.example.com") == \
        "https://explicit.example.com"


def test_template_substitution():
    url = preview.resolve(template="https://pr-{pr}.{repo}.preview.example.com",
                          repo="acme-site", pr_number="42", sha="deadbeef")
    assert url == "https://pr-42.acme-site.preview.example.com"


def test_falls_back_to_deployment_url_when_nothing_else_configured():
    assert preview.resolve(deployment_url_fn=lambda: "https://deployed.example.com") == \
        "https://deployed.example.com"


def test_raises_when_nothing_resolves():
    with pytest.raises(preview.NoPreviewUrlError):
        preview.resolve()


def test_raises_when_deployment_lookup_returns_nothing():
    with pytest.raises(preview.NoPreviewUrlError):
        preview.resolve(deployment_url_fn=lambda: "")
