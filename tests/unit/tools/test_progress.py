"""Tests for tools/progress.py: the JUnit parser, seat names, stub discovery and the report (no
subprocess; the script is loaded from its path)."""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "tools" / "progress.py"


def _load():
    spec = importlib.util.spec_from_file_location("progress", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


m = _load()

# The shape pytest writes with --junitxml (checked against a real run): a module that can't be
# loaded is a case with an empty classname, its dotted path as the name, and an <error>.
JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites name="pytest tests"><testsuite name="pytest" errors="1" failures="1" skipped="3"
 tests="9">
<testcase classname="" name="tests.acceptance.catalogs.test_document">
  <error message="collection failure">ImportError: cannot import name 'DocField'</error>
</testcase>
<testcase classname="tests.acceptance.catalogs.test_records" name="test_passes" />
<testcase classname="tests.acceptance.catalogs.test_records" name="test_param[a.b]" />
<testcase classname="tests.acceptance.catalogs.test_records" name="test_fails">
  <failure message="assert False">assert False</failure>
</testcase>
<testcase classname="tests.acceptance.catalogs.test_records" name="test_stub">
  <skipped type="pytest.skip" message="STUB: build_project_records is not implemented yet">
  </skipped>
</testcase>
<testcase classname="tests.acceptance.retrieval.test_index_and_search" name="test_needs_atlas">
  <skipped type="pytest.skip" message="NEEDS ATLAS-LOCAL: run make up">skip</skipped>
</testcase>
<testcase classname="tests.acceptance.pricing.test_stats" name="test_other_skip">
  <skipped type="pytest.skip" message="some other reason">skip</skipped>
</testcase>
<testcase classname="tests.acceptance.pricing.test_stats" name="test_setup_error">
  <error message="failed on setup with &quot;ValueError&quot;">ValueError</error>
</testcase>
<testcase classname="tests.unit.test_config" name="test_not_acceptance" />
</testsuite></testsuites>
"""


@pytest.fixture
def reports(tmp_path):
    path = tmp_path / "acceptance.xml"
    path.write_text(JUNIT, encoding="utf-8")
    reports = {area: m.AreaReport() for area in m.AREAS}
    m.parse_junit(path, reports)
    return reports


def test_passes_failures_and_stub_skips_are_counted_per_area(reports):
    catalogs = reports["catalogs"]
    assert catalogs.passed == 2  # a parametrized ID with a dot stays in its area
    assert catalogs.stub_skips == 1
    assert "test_records::test_fails" in catalogs.failing


def test_a_module_that_cannot_be_loaded_counts_as_a_failure_of_its_area(reports):
    catalogs = reports["catalogs"]
    assert catalogs.failed == 2  # test_fails, and the module that could not be loaded
    (broken,) = [label for label in catalogs.failing if label.startswith("test_document")]
    assert "could not be loaded" in broken


def test_atlas_other_skips_and_errors(reports):
    assert reports["retrieval"].atlas_skips == 1
    assert reports["retrieval"].stub_skips == 0
    assert reports["pricing"].other_skips == 1
    assert reports["pricing"].failed == 1  # an error in setup is a failure
    assert reports["partners"] == m.AreaReport()  # nothing ran there; tests/unit is ignored


def test_only_the_areas_asked_for_are_filled(tmp_path):
    path = tmp_path / "acceptance.xml"
    path.write_text(JUNIT, encoding="utf-8")
    reports = {"pricing": m.AreaReport()}

    m.parse_junit(path, reports)

    assert list(reports) == ["pricing"]


@pytest.mark.parametrize(
    ("seat", "areas"),
    [
        ("cecilia", ("catalogs",)),
        ("Adi", ("retrieval",)),
        ("kevin", ("pricing", "partners")),
        ("lead", ("platform", "agent", "api", "ledger")),
        ("pricing", ("pricing",)),
        (
            None,
            ("catalogs", "retrieval", "pricing", "partners", "platform", "agent", "api", "ledger"),
        ),
    ],
)
def test_seat_names_map_to_areas(seat, areas):
    assert m.areas_for(seat) == areas


def test_an_unknown_seat_is_an_error():
    with pytest.raises(ValueError, match="unknown seat"):
        m.areas_for("bob")


@pytest.fixture
def fake_seat(tmp_path, monkeypatch):
    """A seat package with stubbed, finished, private, re-exported and broken names."""
    package = tmp_path / "progress_fake_seat"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "stubbed.py").write_text(
        "from nackshop.contracts.stub import stub\n\n"
        "@stub\ndef todo():\n    raise NotImplementedError\n\n"
        "@stub\nclass Todo:\n    pass\n\n"
        "def done():\n    return 1\n\n"
        "@stub\ndef _private():\n    pass\n"
    )
    (package / "reexport.py").write_text("from progress_fake_seat.stubbed import todo  # noqa\n")
    (package / "broken.py").write_text("raise ImportError('boom')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield "progress_fake_seat"
    for name in [name for name in sys.modules if name.startswith("progress_fake_seat")]:
        del sys.modules[name]


def test_stubs_are_found_once_where_they_are_defined(fake_seat):
    stubs, errors = m.find_stubs((fake_seat,))

    assert stubs == ["progress_fake_seat.stubbed.Todo", "progress_fake_seat.stubbed.todo"]
    assert len(errors) == 1 and errors[0].startswith("progress_fake_seat.broken: ImportError")


def test_a_package_that_cannot_be_imported_is_reported():
    stubs, errors = m.find_stubs(("progress_no_such_package",))

    assert stubs == []
    assert errors and "progress_no_such_package" in errors[0]


def test_the_report_names_the_module_that_could_not_be_loaded(reports):
    text = m.render({"catalogs": reports["catalogs"]})

    assert "catalogs   cecilia" in text
    assert "test_document (could not be loaded: none of its tests ran)" in text
