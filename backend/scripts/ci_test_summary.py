"""Print a Markdown summary of a pytest run for the GitHub Actions job summary.

Usage: python scripts/ci_test_summary.py reports/junit.xml reports/coverage.xml

Reads the JUnit report (tests, failures, errors, skipped, time) and the Cobertura coverage
report (line rate). A missing file is reported instead of failing, so the summary also
appears when the tests could not run.
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def junit_rows(path: Path) -> list[str]:
    if not path.exists():
        return ["| Tests | no JUnit report (the tests did not run) |"]
    root = ET.parse(path).getroot()  # noqa: S314 - trusted file, see the module docstring
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = sum(int(s.get("tests", 0)) for s in suites)
    failed = sum(int(s.get("failures", 0)) for s in suites)
    errors = sum(int(s.get("errors", 0)) for s in suites)
    skipped = sum(int(s.get("skipped", 0)) for s in suites)
    seconds = sum(float(s.get("time", 0)) for s in suites)
    passed = total - failed - errors - skipped
    rows = [
        f"| Tests | {total} |",
        f"| Passed | {passed} |",
        f"| Failed | {failed} |",
        f"| Errors | {errors} |",
        f"| Skipped | {skipped} |",
        f"| Time | {seconds:.1f} s |",
    ]
    names = [
        f"{case.get('classname', '')}::{case.get('name', '')}"
        for suite in suites
        for case in suite.iter("testcase")
        if case.find("failure") is not None or case.find("error") is not None
    ]
    if names:
        rows.append("| Failing | " + "<br>".join(names[:20]) + " |")
    return rows


def coverage_row(path: Path) -> str:
    if not path.exists():
        return "| Line coverage | no coverage report |"
    root = ET.parse(path).getroot()  # noqa: S314 - trusted file, see the module docstring
    rate = float(root.get("line-rate", 0)) * 100
    return f"| Line coverage | {rate:.2f} % (gate: 80 %) |"


def main(argv: list[str]) -> int:
    junit = Path(argv[1]) if len(argv) > 1 else Path("reports/junit.xml")
    coverage = Path(argv[2]) if len(argv) > 2 else Path("reports/coverage.xml")
    lines = ["## Backend tests", "", "| Measure | Result |", "| --- | --- |"]
    lines += junit_rows(junit)
    lines.append(coverage_row(coverage))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
