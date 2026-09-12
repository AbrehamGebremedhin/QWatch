"""Optional: upload this run's .qwatch/ to the control plane's ingestion endpoint
(docs/IMPL-3-PHASED-PLAN.md Stage 3 — "the lens"). Entirely opt-in — the Action works standalone
without it, matching docs/ASSESSMENT.md §7's thesis that the engine's memory lives in the
customer's repository and the control plane is a lens over artifacts it doesn't own, not their
custodian. Same zip layout the local runner agent already uploads (qwatch/agent.py) — entries
relative to .qwatch/'s parent, so they start with '.qwatch/'."""

import io
import urllib.error
import urllib.parse
import urllib.request
import zipfile


def zip_qwatch_dir(qdir):
    buf = io.BytesIO()
    base = qdir.parent
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in qdir.rglob("*"):
            if f.is_file():
                z.write(f, arcname=str(f.relative_to(base)))
    return buf.getvalue()


def upload(lens_url, token, full_name, commit_sha, zip_bytes):
    """POST this run's artifacts to the lens. Raises on failure — the caller decides whether a
    lens outage should be logged-and-ignored (it should: the CI check already ran and reported;
    losing the cross-run history/trend view is a degradation, not a build failure)."""
    q = urllib.parse.urlencode({"full_name": full_name, "commit_sha": commit_sha or ""})
    req = urllib.request.Request(f"{lens_url.rstrip('/')}/ingest?{q}", data=zip_bytes,
                                 method="POST", headers={"Authorization": f"Bearer {token}",
                                                         "Content-Type": "application/zip"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()
