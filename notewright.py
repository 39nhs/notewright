#!/usr/bin/env python3
"""notewright plugin entry point: python notewright.py -h"""
import sys
from pathlib import Path

if sys.version_info < (3, 9):
    sys.exit("notewright needs Python 3.9 or newer")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from notewright.cli import main  # noqa: E402

if __name__ == "__main__":
    if sys.argv[1:2] in (["preview"], ["match-timbre"]):
        # Isolate the optional scientific stack from the standard-library CLI.
        import subprocess
        scripts = {"preview": "fix-transcription/scripts/preview.py", "match-timbre": "match-timbre/scripts/match_timbre.py"}
        helper = Path(__file__).resolve().parent / "skills" / scripts[sys.argv[1]]
        sys.exit(subprocess.call([sys.executable, str(helper), *sys.argv[2:]]))
    sys.exit(main())
