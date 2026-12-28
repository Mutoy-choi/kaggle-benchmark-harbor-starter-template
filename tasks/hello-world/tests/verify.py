# /// script
# dependencies = ["pytest==8.4.1", "pytest-json-ctrf==0.3.5"]
# ///
"""Score completed test runs and leave verifier failures unscored."""

import sys
from pathlib import Path

import pytest


class Results:
    def __init__(self) -> None:
        self.calls: list[bool] = []
        self.errors: list[str] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when == "call" and not report.skipped:
            self.calls.append(report.passed)
        elif not report.passed:
            self.errors.append(f"{report.nodeid} ({report.when}: {report.outcome})")


def main(log_dir: Path) -> None:
    results = Results()
    tests = Path(__file__).with_name("test_outputs.py")
    status = pytest.main(
        [str(tests), "--ctrf", str(log_dir / "ctrf.json"), "-rA"],
        plugins=[results],
    )

    if results.errors:
        raise SystemExit("Incomplete verification: " + ", ".join(results.errors))
    passed = all(results.calls)
    expected = pytest.ExitCode.OK if passed else pytest.ExitCode.TESTS_FAILED
    if not results.calls or status != expected:
        raise SystemExit(f"No valid score from pytest (exit {status})")

    (log_dir / "reward.txt").write_text(f"{int(passed)}\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
