"""Per-case run progress, written where a reader can watch it *during* the run.

results.json only lands when the run is over, and until then per-case state exists nowhere but
stdout — which nothing downstream should have to parse. So: write the FULL planned set up front as
`queued`, then mutate each case in place as it moves queued -> running -> its verdict.

One JSON document, rewritten atomically (temp file + os.replace) on every transition. At 150 matrix
cases that is a few KB, so a full rewrite is free and a reader never observes a half-written file.
Deliberately NOT append-only JSONL: a completion log cannot express queued or running rows, and it
has no denominator — which is exactly what a live "7 of 12" needs.

ponytail: no lock. Every caller is the main thread — worker threads run cases, the submit loop and
the result loop that drive these transitions do not.
"""

import json
import os
import tempfile
from pathlib import Path

FILENAME = "progress.json"


def verdict_of(result):
    """The dashboard's verdict for a finished result. 'flaky' is a history judgement, not a
    verdict the run itself produces, so it comes off the classified status."""
    if result.get("status") == "flaky":
        return "flaky"
    return "pass" if result.get("verdict") == "pass" else "fail"


class Progress:
    def __init__(self, run_dir, cases):
        self.path = Path(run_dir) / FILENAME
        self.cases = {
            c["id"]: {"id": c["id"], "title": c.get("title", ""), "area": c.get("area", ""),
                      "status": "queued", "duration_ms": None}
            for c in cases
        }
        self.flush()

    def start(self, case_id):
        self._set(case_id, status="running")

    def resolve(self, result):
        """Mark a case with its verdict. severity and reason ride along because the run panel shows
        them next to the row; the bulky evidence stays in results.json."""
        self._set(result["id"], status=verdict_of(result),
                  duration_ms=round(result.get("duration", 0) * 1000),
                  severity=result.get("severity"), reason=result.get("reason"))

    def skip(self, case_ids):
        """Cost-cap skips are a real outcome on the free tier, not an absence of one."""
        for cid in case_ids:
            self._set(cid, status="skip", flush=False)
        self.flush()

    def _set(self, case_id, flush=True, **fields):
        case = self.cases.get(case_id)
        if case is None:
            return  # a case that isn't in the planned set (filtered/renamed) — nothing to update
        case.update({k: v for k, v in fields.items() if v is not None or k == "duration_ms"})
        if flush:
            self.flush()

    def flush(self):
        payload = json.dumps({"cases": list(self.cases.values())}, default=str)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # temp file in the SAME directory, then replace: os.replace is atomic there, so a reader
        # either sees the previous document or the next one, never a partial write
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(payload)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
