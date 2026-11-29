# Contributing to RuleWake

Run `python3 -m unittest -v` and `sh demo.sh` from the repository root.
Tests use temporary directories and do not require an agent or network.

Useful first contributions:
- Add a synthetic test for a real editor or filesystem workflow not covered yet.
- Document a workflow for manually resuming a session in another editor.
- Improve actionable messages for malformed baselines without exposing file contents.

For a bug report, provide the operating system, Python version, CLI flags
and a minimal synthetic setup. Don't attach your real rule files, session
history, baseline files, paths with personal data, or credentials.

Keep changes small and include a regression test for changes to exit codes,
path handling, or baseline behavior. Avoid runtime dependencies unless
there is a concrete need. Please discuss automatic integrations first.
