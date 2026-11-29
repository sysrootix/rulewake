import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().with_name("rulewake.py")


@unittest.skipUnless(
    os.name == "posix" and hasattr(os, "O_NOFOLLOW"),
    "RuleWake v0.1 requires POSIX",
)
class RuleWakeTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.base = Path(self.temp.name)
        self.project = self.base / "project"
        self.project.mkdir()
        self.rules = self.project / "AGENTS.md"
        self.rules.write_text("# Original rules\n", encoding="utf-8")

    def run_cli(
        self,
        command,
        session="yesterday",
        extra=(),
        expected=0,
        project=None,
    ):
        result = subprocess.run(
            [
                sys.executable,
                str(CLI),
                command,
                "--project",
                str(project or self.project),
                "--session",
                session,
                *extra,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )

        self.assertEqual(
            result.returncode,
            expected,
            msg=f"stdout={result.stdout!r}\nstderr={result.stderr!r}",
        )

        return result

    def ack(self, session="yesterday", extra=()):
        return self.run_cli("ack", session, extra)

    def check_json(self, session="yesterday", expected=0):
        result = self.run_cli(
            "check",
            session,
            extra=("--json",),
            expected=expected,
        )
        return json.loads(result.stdout)

    def state_files(self):
        return sorted((self.project / ".rulewake").glob("*.json"))

    def test_clean_baseline(self):
        self.ack()

        self.assertEqual(
            self.check_json(),
            {
                "session": "yesterday",
                "added": [],
                "changed": [],
                "deleted": [],
            },
        )

    def test_uncommitted_change_and_read_only_check(self):
        self.ack()

        baseline, = self.state_files()
        before_bytes = baseline.read_bytes()
        before_mtime = baseline.stat().st_mtime_ns

        # No Git repository or committed changes are required.
        self.rules.write_text(
            "# Updated instructions\n",
            encoding="utf-8",
        )

        first = self.check_json(expected=1)
        second = self.check_json(expected=1)

        self.assertEqual(first, second)
        self.assertEqual(first["changed"], ["AGENTS.md"])
        self.assertEqual(first["added"], [])
        self.assertEqual(first["deleted"], [])

        self.assertEqual(baseline.read_bytes(), before_bytes)
        self.assertEqual(baseline.stat().st_mtime_ns, before_mtime)

        self.ack()
        self.assertEqual(self.check_json()["changed"], [])

    def test_two_sessions_are_independent(self):
        self.ack("Session")
        self.rules.write_text("# New rules\n", encoding="utf-8")
        self.ack("session")

        # Even case-distinct labels remain independent.
        self.assertEqual(len(self.state_files()), 2)
        self.assertEqual(
            self.check_json("Session", expected=1)["changed"],
            ["AGENTS.md"],
        )
        self.assertEqual(
            self.check_json("session")["changed"],
            [],
        )

    def test_added_and_deleted_paths(self):
        self.ack()

        self.rules.unlink()
        (self.project / "CLAUDE.md").write_text(
            "# New instructions\n",
            encoding="utf-8",
        )

        result = self.check_json(expected=1)

        self.assertEqual(result["added"], ["CLAUDE.md"])
        self.assertEqual(result["changed"], [])
        self.assertEqual(result["deleted"], ["AGENTS.md"])

    def test_explicit_scope_has_no_false_attribution(self):
        nested = self.project / "docs"
        nested.mkdir()
        custom = nested / "rules.md"
        custom.write_text("# Custom rules\n", encoding="utf-8")

        self.ack(
            extra=(
                "--file", "docs/rules.md",
                "--file", "docs/future.md",
            )
        )

        # This path was never selected for this session.
        self.rules.write_text("# Untracked update\n", encoding="utf-8")

        self.assertEqual(self.check_json()["changed"], [])

        # Same content at a different selected path is not falsely
        # described as a modification of the original path.
        custom.rename(nested / "future.md")

        result = self.check_json(expected=1)
        self.assertEqual(result["added"], ["docs/future.md"])
        self.assertEqual(result["changed"], [])
        self.assertEqual(result["deleted"], ["docs/rules.md"])

    def test_missing_baseline_does_not_create_state(self):
        result = self.run_cli("check", expected=2)

        self.assertIn("no baseline", result.stderr.lower())
        self.assertFalse((self.project / ".rulewake").exists())

    def test_unknown_session_is_not_confused_with_existing_one(self):
        self.ack("known")

        result = self.run_cli("check", "other", expected=2)

        self.assertIn("no baseline", result.stderr.lower())
        self.assertEqual(len(self.state_files()), 1)

    def test_relative_paths_only(self):
        invalid = [
            "../outside.md",
            "/outside.md",
            "docs/../AGENTS.md",
            "docs//rules.md",
            "rules.txt",
            ".rulewake/rules.md",
            "docs\\rules.md",
        ]

        for path in invalid:
            with self.subTest(path=path):
                self.run_cli(
                    "ack",
                    extra=("--file", path),
                    expected=2,
                )

        self.assertFalse((self.project / ".rulewake").exists())

    def test_invalid_session_label(self):
        self.run_cli("ack", "../outside", expected=2)
        self.assertFalse((self.project / ".rulewake").exists())

    def test_symlink_file_escape_rejected(self):
        outside = self.base / "outside.md"
        outside.write_text("PRIVATE OUTSIDE CONTENT", encoding="utf-8")

        self.rules.unlink()
        self.rules.symlink_to(outside)

        result = self.run_cli("ack", expected=2)

        self.assertNotIn("PRIVATE OUTSIDE CONTENT", result.stdout)
        self.assertNotIn("PRIVATE OUTSIDE CONTENT", result.stderr)
        self.assertFalse((self.project / ".rulewake").exists())


    def test_symlink_directory_escape_rejected(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "rules.md").write_text("PRIVATE", encoding="utf-8")
        (self.project / "docs").symlink_to(outside, target_is_directory=True)
        out = self.run_cli("ack", extra=("--file", "docs/rules.md"), expected=2)
        self.assertNotIn("PRIVATE", out.stderr)
        self.assertEqual(self.state_files(), [])

if __name__ == "__main__":
    unittest.main()
