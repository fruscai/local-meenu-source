import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from checkin import baseline

ROOT = Path(__file__).resolve().parent


class CheckinTests(unittest.TestCase):
    def test_cli_only_evidence_backed_completion(self):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "checkin.py"), str(ROOT / "fixtures/example"), "--json"],
            check=True, capture_output=True, text=True,
        )
        output = json.loads(result.stdout)
        self.assertEqual([item["status"] for item in output["items"]], ["blocked", "verified complete"])
        self.assertEqual(output["actions"], ["notes.md#calibration"])

    def test_missing_evidence_downgrades_completion(self):
        output = baseline({"old.md": "\n## Sample\nTask: Sample\nDate: 2024-01-03\n"
                                      "State: verified complete\nEvidence: absent.md#x\n"})
        self.assertEqual(output["items"][0]["status"], "reported")

    def test_conflicting_equal_date_does_not_claim_completion(self):
        output = baseline({
            "a.md": "\n## Sample\nTask: Sample\nDate: 2024-01-03\nState: blocked\n",
            "b.md": "\n## Sample\nTask: Sample\nDate: 2024-01-03\nState: planned\n",
        })
        self.assertEqual(output["items"][0]["status"], "unknown")

    def test_outside_fixture_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            Path(temp, "notes.md").write_text("Synthetic", encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", str(ROOT / "checkin.py"), temp],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertIn("inside local_meenu/fixtures", result.stderr)


if __name__ == "__main__":
    unittest.main()
