"""Run the existing offline result checks during server test discovery."""

from pathlib import Path
import runpy
import sys
from unittest.mock import patch


def load_tests(loader, tests, pattern):
    tool = Path(__file__).resolve().parents[2] / "tools" / "check_team_results.py"
    # The standalone tool adds the server directory to sys.path. Keep that change local.
    with patch.object(sys, "path", sys.path.copy()):
        module = runpy.run_path(str(tool), run_name="check_team_results")
    tests.addTests(loader.loadTestsFromTestCase(module["ResultsTest"]))
    return tests
