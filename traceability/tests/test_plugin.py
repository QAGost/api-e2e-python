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


EXTERNAL = """
system: Demo
requirements:
  - id: R-1
    title: Tested by pytest
    source: GET /demo
    criteria:
      - {id: R-1.AC1, text: passes}
  - id: P-1
    title: Tested by k6
    source: GET /demo
    verified_by: k6
    criteria:
      - {id: P-1.AC1, text: fast enough}
      - {id: P-1.AC2, text: rarely fails}
"""


@pytest.fixture
def external_project(pytester: pytest.Pytester):
    pytester.makefile(".yaml", criteria=EXTERNAL)
    pytester.makeini("""
        [pytest]
        requirements_file = criteria.yaml
        trace_paths = suite
        trace_report_dir = out
        trace_external_results = evidence/*.json
    """)
    pytester.mkdir("suite")
    (pytester.path / "suite" / "test_a.py").write_text(
        "import pytest\n@pytest.mark.verifies('R-1.AC1')\ndef test_ok(): pass\n"
    )
    pytester.mkdir("evidence")
    return pytester


def evidence(project, results):
    data = {"tool": "k6", "source": "scripts/smoke.js", "finished_at": "2026-11-29T21:00:00Z", "results": results}
    (project.path / "evidence" / "smoke.criteria.json").write_text(json.dumps(data), encoding="utf-8")


def test_external_criteria_without_evidence_are_not_run_not_uncovered(external_project):
    result = run(external_project, "--trace-strict")

    assert result.ret == pytest.ExitCode.OK
    m = matrix(external_project)
    assert m["P-1.AC1"]["status"] == "not run"
    assert m["P-1.AC1"]["tests"] == [{"nodeid": "k6: no result file", "outcome": "not run"}]


def test_external_evidence_rolls_up_to_its_criteria(external_project):
    evidence(
        external_project,
        [
            {"criterion": "P-1.AC1", "check": "p(95)<1500", "outcome": "passed", "observed": "237 ms"},
            {"criterion": "P-1.AC2", "check": "rate<0.01", "outcome": "failed", "observed": "3.00 %"},
        ],
    )

    run(external_project)

    m = matrix(external_project)
    assert m["P-1.AC1"]["status"] == "passing"
    assert m["P-1.AC2"]["status"] == "failing"
    assert m["P-1.AC1"]["tests"] == [{"nodeid": "k6: p(95)<1500 = 237 ms", "outcome": "passed"}]
    md = (external_project.path / "out" / "traceability.md").read_text(encoding="utf-8")
    assert "External evidence:** k6: scripts/smoke.js" in md
    assert "verified by **k6**" in md


def test_evidence_naming_an_unknown_criterion_is_a_usage_error(external_project):
    evidence(external_project, [{"criterion": "P-9.AC1", "check": "x", "outcome": "passed"}])

    result = run(external_project)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*unknown criterion id 'P-9.AC1'*"])


def test_evidence_outside_the_project_via_option(external_project):
    outside = external_project.path.parent / f"{external_project.path.name}-k6.criteria.json"
    outside.write_text(
        json.dumps({"tool": "k6", "results": [{"criterion": "P-1.AC1", "check": "p(95)<1500", "outcome": "passed"}]}),
        encoding="utf-8",
    )

    # One token with "=": pytest derives its rootdir from path-like arguments, option values included.
    run(external_project, f"--external-results=../{outside.name}")

    assert matrix(external_project)["P-1.AC1"]["status"] == "passing"
