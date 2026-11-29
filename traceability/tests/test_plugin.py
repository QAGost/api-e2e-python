"""Unit tests for the traceability plugin (no network)."""

import json

import pytest

REQUIREMENTS = """
system: Demo
requirements:
  - id: R-1
    title: Demo requirement
    source: GET /demo
    criteria:
      - {id: R-1.AC1, text: passes}
      - {id: R-1.AC2, text: fails}
      - {id: R-1.AC3, text: known defect}
      - {id: R-1.AC4, text: nobody tests this}
"""


@pytest.fixture
def project(pytester: pytest.Pytester):
    pytester.makefile(".yaml", criteria=REQUIREMENTS)
    pytester.makeini("""
        [pytest]
        requirements_file = criteria.yaml
        trace_paths = suite
        trace_report_dir = out
    """)
    pytester.mkdir("suite")
    return pytester


def run(pytester, *args):
    return pytester.runpytest("-p", "traceability.pytest_plugin", *args)


def matrix(pytester):
    data = json.loads((pytester.path / "out" / "traceability.json").read_text(encoding="utf-8"))
    return {c["id"]: c for r in data["requirements"] for c in r["criteria"]}


def test_outcomes_roll_up_to_criteria(project):
    (project.path / "suite" / "test_demo.py").write_text("""
import pytest
@pytest.mark.verifies("R-1.AC1")
def test_ok(): pass
@pytest.mark.verifies("R-1.AC1", "R-1.AC2")
def test_bad(): assert False
@pytest.mark.verifies("R-1.AC3")
@pytest.mark.xfail(strict=True, reason="defect")
def test_defect(): assert False
""")
    result = run(project)

    result.assert_outcomes(passed=1, failed=1, xfailed=1)
    m = matrix(project)
    assert {cid: c["status"] for cid, c in m.items()} == {
        "R-1.AC1": "failing",
        "R-1.AC2": "failing",
        "R-1.AC3": "known defect",
        "R-1.AC4": "uncovered",
    }
    assert {t["outcome"] for t in m["R-1.AC1"]["tests"]} == {"passed", "failed"}
    assert "Demo" in (project.path / "out" / "traceability.md").read_text(encoding="utf-8")


def test_test_without_marker_is_a_usage_error(project):
    (project.path / "suite" / "test_demo.py").write_text("def test_untraced(): pass\n")

    result = run(project)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*test_untraced: no @pytest.mark.verifies*"])


def test_unknown_criterion_is_a_usage_error(project):
    (project.path / "suite" / "test_demo.py").write_text(
        "import pytest\n@pytest.mark.verifies('R-9.AC1')\ndef test_x(): pass\n"
    )

    result = run(project)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*unknown criterion id(s) R-9.AC1*"])


def test_strict_fails_a_green_run_with_uncovered_criteria(project):
    (project.path / "suite" / "test_demo.py").write_text(
        "import pytest\n@pytest.mark.verifies('R-1.AC1')\ndef test_ok(): pass\n"
    )

    assert run(project).ret == pytest.ExitCode.OK
    assert run(project, "--trace-strict").ret == pytest.ExitCode.TESTS_FAILED


def test_deselected_tests_count_as_not_run(project):
    (project.path / "suite" / "test_demo.py").write_text("""
import pytest
@pytest.mark.verifies("R-1.AC1")
def test_ok(): pass
@pytest.mark.verifies("R-1.AC2")
def test_other(): pass
""")
    run(project, "-k", "test_ok")

    m = matrix(project)
    assert m["R-1.AC1"]["status"] == "passing"
    assert m["R-1.AC2"]["status"] == "not run"


def test_partial_path_selection_skips_the_coverage_check(project):
    (project.path / "suite" / "test_a.py").write_text(
        "import pytest\n@pytest.mark.verifies('R-1.AC1')\ndef test_ok(): pass\n"
    )

    result = run(project, "suite/test_a.py", "--trace-strict")

    assert result.ret == pytest.ExitCode.OK
    result.stdout.fnmatch_lines(["*partial run*"])
    assert not (project.path / "out" / "traceability.json").exists()


def test_invalid_requirements_file_is_a_usage_error(pytester: pytest.Pytester):
    pytester.makefile(".yaml", criteria="requirements:\n  - {id: R-1, criteria: [{id: X.AC1, text: t}]}\n")
    pytester.makeini("[pytest]\nrequirements_file = criteria.yaml\n")

    result = run(pytester)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*must be prefixed with its requirement id*"])
