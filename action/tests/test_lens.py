from pathlib import Path

from qwatch_action import lens


def test_zip_qwatch_dir_uses_dotqwatch_relative_arcnames(tmp_path):
    qdir = tmp_path / ".qwatch"
    (qdir / "runs" / "r1").mkdir(parents=True)
    (qdir / "runs" / "r1" / "results.json").write_text("{}", encoding="utf-8")
    (qdir / "history.json").write_text("{}", encoding="utf-8")

    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(lens.zip_qwatch_dir(qdir)))
    names = set(z.namelist())
    assert ".qwatch/history.json" in names
    assert ".qwatch/runs/r1/results.json" in names


def test_upload_posts_the_zip_with_query_params_and_bearer_token(monkeypatch):
    captured = {}

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"ok"

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["data"] = req.data
        return FakeResp()

    monkeypatch.setattr(lens.urllib.request, "urlopen", fake_urlopen)
    lens.upload("https://api.example.com/", "tok", "o/r", "sha123", b"zipbytes")
    assert captured["url"] == "https://api.example.com/ingest?full_name=o%2Fr&commit_sha=sha123"
    assert captured["headers"]["Authorization"] == "Bearer tok"
    assert captured["data"] == b"zipbytes"
