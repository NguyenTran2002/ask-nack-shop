"""Fail a seat's pull request if it changes files outside that seat's folders.

Runs in CI on every pull request (.github/workflows/folders.yml); standard library only. The
branch prefix names the seat (ARCHITECTURE.md Section 12.1). Locally:

    python3 tools/check_folders.py --branch cecilia/quirks --base origin/main

For tests, CHANGED_FILES (one path per line) replaces the git diff.
"""

import argparse
import os
import subprocess
import sys

SEAT_FOLDERS = {
    "cecilia": ["src/nackshop/catalogs/", "tests/unit/catalogs/", "reports/catalogs/"],
    "adi": ["src/nackshop/retrieval/", "tests/unit/retrieval/", "reports/retrieval/"],
    "kevin": [
        "src/nackshop/partners/",
        "src/nackshop/pricing/",
        "tests/unit/partners/",
        "tests/unit/pricing/",
        "reports/partners/",
    ],
}
LEAD_PREFIXES = ("nguyen/", "main")


def changed_files(base: str) -> list[str]:
    if "CHANGED_FILES" in os.environ:
        return [f for f in os.environ["CHANGED_FILES"].splitlines() if f.strip()]
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"], check=True, capture_output=True, text=True
    )
    return [f for f in out.stdout.splitlines() if f.strip()]


def check(branch: str, files: list[str]) -> list[str]:
    """Return the problems; an empty list means the change is allowed."""
    if branch.startswith(LEAD_PREFIXES):
        return []
    seat = branch.split("/", 1)[0]
    allowed = SEAT_FOLDERS.get(seat)
    if allowed is None:
        return [
            f"Branch '{branch}' doesn't start with a seat name ({', '.join(SEAT_FOLDERS)}). "
            "Rename it to <seat>/<topic>, or ask the lead."
        ]
    return [
        f"{f}: outside {seat}'s folders ({', '.join(allowed)})"
        for f in files
        if not f.startswith(tuple(allowed))
    ]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--branch", default=os.environ.get("GITHUB_HEAD_REF", ""))
    p.add_argument("--base", default="origin/main")
    args = p.parse_args()
    if not args.branch:
        sys.exit("No branch given (--branch, or GITHUB_HEAD_REF in CI).")
    files = changed_files(args.base)
    problems = check(args.branch, files)
    if problems:
        print("This pull request changes files outside its seat's folders:\n")
        print("\n".join(f"  - {p}" for p in problems))
        print(
            "\nMove the change into your own folders, or undo it and put the request in a "
            "'Note for the lead' in the pull request (ARCHITECTURE.md Section 12.1)."
        )
        sys.exit(1)
    print(f"OK: {len(files)} changed files, all inside the folders for '{args.branch}'.")


if __name__ == "__main__":
    main()
