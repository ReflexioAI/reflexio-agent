"""Check each executable Python source file in a coverage.py JSON report."""

import json
import sys
from pathlib import Path


def check(report):
    files = report["files"]
    if not files:
        raise ValueError("No Python coverage data")
    failed = False
    for path, data in sorted(files.items()):
        summary = data["summary"]
        total = summary["num_statements"] + summary["num_branches"]
        covered = summary["covered_lines"] + summary["covered_branches"]
        if total and 10 * covered <= 9 * total:
            print(f"{path}: {covered}/{total} ({covered / total:.2%}); must exceed 90%")
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(check(json.loads(Path(sys.argv[1]).read_text())))
