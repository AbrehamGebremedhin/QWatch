"""What action.yml actually runs. Kept to one line of substance on purpose — everything
testable lives in qwatch_action/, importable without a GitHub Actions environment."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qwatch_action.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
