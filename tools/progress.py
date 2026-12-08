"""Each seat's unfinished work: acceptance-test counts and the entry points still marked @stub.

Usage (from the repo root; `make progress [SEAT=cecilia|adi|kevin|lead]`):

    uv run tools/progress.py [--seat cecilia|adi|kevin|lead|<area>]

Runs `pytest tests/acceptance -q -rs` in a subprocess (only the seat's areas with --seat) and
prints, per area: passed; failed (failures, errors, and test modules that could not be loaded,
whose tests then can't run); `STUB:` skips, which are unfinished work and never passes;
`NEEDS ATLAS-LOCAL` skips (start local Atlas with `make up`, then run this again); other skips.
Then the entry points still marked `@stub`, found by importing every module of the area's package
and checking `is_stub` on its public names, so a stub without an acceptance test (like
`ShopifyCatalogClient`) counts too. Standard library only, plus pytest; it runs in the
project's environment (`uv run`), because it imports `nackshop`.

Exit status 0 when the report is complete, failing tests included; 1 when pytest itself could not
run; 2 for an unknown seat.
"""

import argparse
import importlib
import pkgutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from nackshop.contracts.stub import STUB_SKIP_PREFIX, is_stub

ROOT = Path(__file__).resolve().parent.parent
ACCEPTANCE = Path("tests") / "acceptance"
NEEDS_ATLAS_PREFIX = "NEEDS ATLAS-LOCAL"  # tests/conftest.py's skip reason

AREAS: tuple[str, ...] = (
    "catalogs",
    "retrieval",
    "pricing",
    "partners",
    "platform",
    "agent",
    "api",
    "ledger",
)
AREA_SEAT: dict[str, str] = {
    "catalogs": "cecilia",
    "retrieval": "adi",
    "pricing": "kevin",
    "partners": "kevin",
    "platform": "lead",
    "agent": "lead",
    "api": "lead",
    "ledger": "lead",
}
SEAT_AREAS: dict[str, tuple[str, ...]] = {
    "cecilia": ("catalogs",),
    "adi": ("retrieval",),
    "kevin": ("pricing", "partners"),
    "lead": ("platform", "agent", "api", "ledger"),
}
AREA_PACKAGES: dict[str, tuple[str, ...]] = {
    "catalogs": ("nackshop.catalogs",),
    "retrieval": ("nackshop.retrieval",),
    "pricing": ("nackshop.pricing",),
    "partners": ("nackshop.partners",),
    "platform": (),
    "agent": ("nackshop.agent",),
    "api": ("nackshop.api",),
    "ledger": ("nackshop.ledger",),
}
PYTEST_COMPLETED = {0, 1, 5}  # all passed; some failed; nothing collected


@dataclass
class AreaReport:
    passed: int = 0
    failed: int = 0  # failures, errors, and test modules that could not be loaded
    stub_skips: int = 0
    atlas_skips: int = 0
    other_skips: int = 0
    failing: list[str] = field(default_factory=list)
    stubs: list[str] = field(default_factory=list)  # entry points still marked @stub
    import_errors: list[str] = field(default_factory=list)


def areas_for(seat: str | None) -> tuple[str, ...]:
    """The areas a seat name (or an area name) covers; every area when none is given."""
    if not seat:
        return AREAS
    key = seat.strip().lower()
    if key in SEAT_AREAS:
        return SEAT_AREAS[key]
    if key in AREAS:
        return (key,)
    raise ValueError(f"unknown seat {seat!r}: use cecilia, adi, kevin or lead, or an area {AREAS}")


def run_acceptance_tests(areas: tuple[str, ...], junit: Path) -> subprocess.CompletedProcess:
    folders = [str(ACCEPTANCE / area) for area in areas if (ROOT / ACCEPTANCE / area).is_dir()]
    command = [
        sys.executable,
        "-m",
        "pytest",
        *folders,
        "-q",
        "-rs",
        "-p",
        "no:cacheprovider",
        "--continue-on-collection-errors",
        f"--junitxml={junit}",
    ]
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)


def _area_and_label(classname: str, name: str) -> tuple[str | None, str, bool]:
    """The area of a JUnit test case (the folder under tests/acceptance/), a short label, and
    whether it stands for a module that could not be loaded. pytest records such a module as a
    case with an empty classname and the module's dotted path as its name."""
    broken = not classname
    parts = (name if broken else classname).split(".")
    if "acceptance" not in parts or parts.index("acceptance") + 1 >= len(parts):
        return None, name, broken
    at = parts.index("acceptance") + 1
    module = ".".join(parts[at + 1 :]) or parts[at]
    if broken:
        return parts[at], f"{module} (could not be loaded: none of its tests ran)", True
    return parts[at], f"{module}::{name}", False


def parse_junit(path: Path, reports: dict[str, AreaReport]) -> None:
    for case in ET.parse(path).getroot().iter("testcase"):
        area, label, broken = _area_and_label(case.get("classname") or "", case.get("name") or "")
        if area not in reports:
            continue
        report = reports[area]
        skipped = case.find("skipped")
        if broken or case.find("failure") is not None or case.find("error") is not None:
            report.failed += 1
            report.failing.append(label)
        elif skipped is not None:
            reason = skipped.get("message") or ""
            if reason.startswith(STUB_SKIP_PREFIX):
                report.stub_skips += 1
            elif reason.startswith(NEEDS_ATLAS_PREFIX):
                report.atlas_skips += 1
            else:
                report.other_skips += 1
        else:
            report.passed += 1


def find_stubs(packages: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """Public functions and classes still marked @stub in every module of `packages`, and the
    modules that failed to import."""
    stubs: set[str] = set()
    errors: list[str] = []
    for package_name in packages:
        try:
            package = importlib.import_module(package_name)
        except Exception as exc:  # a seat's broken module must not stop the report
            errors.append(f"{package_name}: {type(exc).__name__}: {exc}")
            continue
        names = [package_name]
        names += [
            info.name
            for info in pkgutil.walk_packages(
                package.__path__, f"{package_name}.", onerror=lambda name: errors.append(name)
            )
        ]
        for module_name in names:
            try:
                module = importlib.import_module(module_name)
            except Exception as exc:
                errors.append(f"{module_name}: {type(exc).__name__}: {exc}")
                continue
            for name, obj in vars(module).items():
                defined_here = getattr(obj, "__module__", None) == module_name
                if not name.startswith("_") and defined_here and is_stub(obj):
                    stubs.add(f"{module_name}.{name}")
    return sorted(stubs), errors


def render(reports: dict[str, AreaReport]) -> str:
    header = f"{'area':<10} {'seat':<8} {'passed':>6} {'failed':>6} {'STUB:':>6} "
    header += f"{'no-atlas':>8} {'skipped':>7} {'@stub':>6}"
    lines = [
        f"make progress, {datetime.now():%Y-%m-%d %H:%M}: acceptance tests (tests/acceptance/)",
        "",
        header,
    ]
    for area, r in reports.items():
        lines.append(
            f"{area:<10} {AREA_SEAT[area]:<8} {r.passed:>6} {r.failed:>6} {r.stub_skips:>6} "
            f"{r.atlas_skips:>8} {r.other_skips:>7} {len(r.stubs):>6}"
        )
    lines += [
        "",
        "STUB: skips and @stub entry points are unfinished work, never passes. A test module that",
        "could not be loaded counts as one failure; its tests are not counted until it loads.",
    ]
    for area, r in reports.items():
        if not (r.stubs or r.failing or r.import_errors):
            continue
        lines += ["", f"{area} ({AREA_SEAT[area]})"]
        lines += [f"  still @stub:  {name}" for name in r.stubs]
        lines += [f"  failing:      {label}" for label in r.failing]
        lines += [f"  import error: {error}" for error in r.import_errors]
    atlas = sum(r.atlas_skips for r in reports.values())
    if atlas:
        lines += ["", f"{atlas} test(s) need local Atlas: run `make up`, then this again."]
    if any(r.failing for r in reports.values()):
        lines += ["", "Details: uv run pytest tests/acceptance/<area> -rs"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--seat", help="cecilia, adi, kevin or lead (or an area); default: all")
    args = parser.parse_args(argv)
    try:
        areas = areas_for(args.seat)
    except ValueError as exc:
        print(f"make progress: {exc}", file=sys.stderr)
        return 2

    reports = {area: AreaReport() for area in areas}
    with tempfile.TemporaryDirectory(prefix="nackshop-progress-") as tmp:
        junit = Path(tmp) / "acceptance.xml"
        result = run_acceptance_tests(areas, junit)
        if result.returncode not in PYTEST_COMPLETED or not junit.exists():
            print(result.stdout[-4000:] + result.stderr[-4000:], file=sys.stderr)
            print(f"make progress: pytest stopped (exit {result.returncode})", file=sys.stderr)
            return 1
        parse_junit(junit, reports)
    for area in areas:
        reports[area].stubs, reports[area].import_errors = find_stubs(AREA_PACKAGES[area])
    print(render(reports))
    return 0


if __name__ == "__main__":
    sys.exit(main())
