"""Pytest plugin: trace every acceptance test to the criteria it verifies.

Usage in a test:

    @pytest.mark.verifies("CART-01.AC2")
    def test_adding_a_product_creates_a_line(...): ...

What it enforces at collection time (the run stops with a usage error):
  * every test under the traced paths carries at least one `verifies` marker;
  * every id it names exists in the requirements file.

What it produces after the run (in --trace-report-dir, default reports/):
  * traceability.json  requirement -> criterion -> tests -> outcome
  * traceability.md    the same as a readable matrix (also appended to the
                       GitHub Actions job summary when run there)

With --trace-strict the run fails if any criterion has no test.

Criteria of a requirement marked `verified_by: <tool>` are verified outside pytest (e.g.
by k6). Their evidence is read from JSON files (--external-results, default
reports/external/*.json) of the form:

    {"tool": "k6", "source": "...", "finished_at": "...",
     "results": [{"criterion": "PERF-01.AC1", "check": "...", "outcome": "passed",
                  "observed": "237 ms"}]}

Without a file, such criteria show as "not run" rather than "uncovered".
"""

from __future__ import annotations

import datetime as dt
import glob
import json
import os
from pathlib import Path

import pytest

from . import report
from .model import UNCOVERED, RequirementsError, load, worst

MARKER = "verifies"
PLUGIN_NAME = "traceability"


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("traceability")
    group.addoption("--requirements", help="acceptance criteria file (overrides ini requirements_file)")
    group.addoption("--trace-report-dir", help="where to write the traceability matrix (default: reports)")
    group.addoption(
        "--trace-strict",
        action="store_true",
        default=None,
        help="fail the run when an acceptance criterion has no test",
    )
    parser.addini("requirements_file", "acceptance criteria file", default="specs/acceptance_criteria.yaml")
    parser.addini("trace_paths", "test paths whose tests must declare @verifies", type="args", default=["acceptance"])
    parser.addini("trace_report_dir", "where to write the traceability matrix", default="reports")
    parser.addini("trace_strict", "fail the run when a criterion has no test", type="bool", default=False)
    # Pass as --external-results=PATH (one token): pytest picks its rootdir from path-like
    # arguments, and a separate "../x" value would be taken for one.
    group.addoption(
        "--external-results",
        action="append",
        metavar="GLOB",
        help="evidence files from tools other than pytest (default: ini trace_external_results)",
    )
    parser.addini(
        "trace_external_results", "globs of external evidence files", type="args", default=["reports/external/*.json"]
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", f"{MARKER}(*criterion_ids): acceptance criteria this test verifies")
    if config.option.help:
        return
    path = Path(config.getoption("--requirements") or config.getini("requirements_file"))
    if not path.is_absolute():
        path = config.rootpath / path
    try:
        header, requirements = load(path)
    except RequirementsError as e:
        raise pytest.UsageError(f"invalid acceptance criteria: {e}") from None
    config.pluginmanager.register(Traceability(config, header, requirements), PLUGIN_NAME)


class Traceability:
    def __init__(self, config: pytest.Config, header: dict, requirements):
        self.config = config
        self.header = header
        self.requirements = requirements
        self.criteria = {c.id: c for r in requirements for c in r.criteria}
        self.outcomes: dict[str, str] = {}
        self.item_criteria: dict[str, list[str]] = {}
        # Other plugins/conftests may add facts (e.g. the target URL) to the report header.
        self.meta: dict[str, str] = {}
        root = config.rootpath
        self.traced_paths = [(root / p).resolve() for p in config.getini("trace_paths")]
        self._load_external_evidence()

    def _load_external_evidence(self) -> None:
        for c in self.criteria.values():
            if c.verified_by:
                c.tests[f"{c.verified_by}: no result file"] = "not run"
        patterns = self.config.getoption("--external-results") or self.config.getini("trace_external_results")
        # glob.glob, not Path.glob: patterns may be absolute or climb out of the repo
        # (--external-results ../k6-toolshop-load/smoke.criteria.json).
        files = sorted(
            {Path(f).resolve() for pattern in patterns for f in glob.glob(str(self.config.rootpath / pattern))}
        )
        problems, sources = [], []
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                results = data["results"]
            except (ValueError, KeyError) as e:
                problems.append(f"{path}: not an evidence file ({e})")
                continue
            tool = data.get("tool", path.stem)
            sources.append(f"{tool}: {data.get('source', path.name)} ({data.get('finished_at', 'time unknown')})")
            for r in results:
                criterion = self.criteria.get(r.get("criterion"))
                if criterion is None:
                    problems.append(f"{path}: unknown criterion id {r.get('criterion')!r}")
                    continue
                criterion.tests.pop(f"{criterion.verified_by}: no result file", None)
                observed = f" = {r['observed']}" if r.get("observed") else ""
                outcome = r.get("outcome") if r.get("outcome") in ("passed", "failed", "not run") else "error"
                criterion.tests[f"{tool}: {r.get('check', '?')}{observed}"] = outcome
        if problems:
            raise pytest.UsageError("external evidence rejected:\n  " + "\n  ".join(problems))
        if sources:
            self.meta["external"] = "; ".join(sources)

    def _is_traced(self, item: pytest.Item) -> bool:
        p = Path(item.path).resolve()
        return any(p == t or t in p.parents for t in self.traced_paths)

    def _collected_all_traced_paths(self) -> bool:
        """Coverage is only meaningful when every traced path was in scope of this run.

        `pytest acceptance/test_cart.py` or `pytest traceability/tests` would otherwise
        report every criterion outside that selection as uncovered. (-k/-m deselection is
        fine: deselected tests still count as coverage, with outcome "not run".)
        """
        args = [a.split("::")[0] for a in self.config.args]
        roots = [(self.config.invocation_params.dir / a).resolve() for a in args]
        return all(any(t == r or r in t.parents for r in roots) for t in self.traced_paths)

    # Run before -k/-m deselection so deselected tests still count as coverage ("not run").
    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        problems = []
        for item in items:
            ids = [i for m in item.iter_markers(MARKER) for i in m.args]
            if not ids:
                if self._is_traced(item):
                    problems.append(f"{item.nodeid}: no @pytest.mark.{MARKER}(...) marker")
                continue
            unknown = [i for i in ids if i not in self.criteria]
            if unknown:
                problems.append(f"{item.nodeid}: unknown criterion id(s) {', '.join(unknown)}")
                continue
            self.item_criteria[item.nodeid] = ids
            item.user_properties.append((MARKER, " ".join(ids)))  # lands in --junitxml
            for cid in ids:
                self.criteria[cid].tests[item.nodeid] = "not run"
        if problems:
            raise pytest.UsageError("traceability check failed:\n  " + "\n  ".join(problems))

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.nodeid not in self.item_criteria:
            return
        if report.when == "call" or not report.passed:
            if hasattr(report, "wasxfail"):
                outcome = "xfailed" if report.skipped else "xpassed"
            elif report.failed and report.when != "call":
                outcome = "error"
            else:
                outcome = report.outcome
            self.outcomes[report.nodeid] = worst(self.outcomes.get(report.nodeid), outcome)

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        self.complete = self._collected_all_traced_paths()
        if not self.complete:
            return
        for nodeid, cids in self.item_criteria.items():
            for cid in cids:
                self.criteria[cid].tests[nodeid] = self.outcomes.get(nodeid, "not run")
        # External evidence counts as covered for the strict check, so a run is only strict about
        # the criteria pytest itself is responsible for.

        meta = {**self.meta, "finished_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC")}
        out_dir = Path(self.config.getoption("--trace-report-dir") or self.config.getini("trace_report_dir"))
        if not out_dir.is_absolute():
            out_dir = self.config.rootpath / out_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "traceability.json").write_text(
            json.dumps(report.to_json(self.header, meta, self.requirements), indent=2), encoding="utf-8"
        )
        mutation_file = out_dir / "mutation.json"
        mutation = json.loads(mutation_file.read_text(encoding="utf-8")) if mutation_file.exists() else None
        markdown = report.to_markdown(self.header, meta, self.requirements, mutation)
        (out_dir / "traceability.md").write_text(markdown, encoding="utf-8")
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a", encoding="utf-8") as f:
                f.write(markdown)
        self.report_dir = out_dir

        strict = self.config.getoption("--trace-strict")
        if strict is None:
            strict = self.config.getini("trace_strict")
        self.uncovered = [c.id for c in self.criteria.values() if c.status == UNCOVERED]
        if strict and self.uncovered and session.exitstatus == 0:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter) -> None:
        tr = terminalreporter
        tr.section("acceptance traceability")
        if not getattr(self, "complete", False):
            tr.write_line("partial run (not every traced path was selected): matrix not written, coverage not checked")
            return
        for line in report.terminal_lines(self.requirements):
            tr.write_line(line)
        if getattr(self, "report_dir", None):
            tr.write_line(f"matrix: {self.report_dir / 'traceability.md'}")
        if getattr(self, "uncovered", None):
            tr.write_line(
                f"{len(self.uncovered)} criteria have no test (fails the run with --trace-strict)", yellow=True
            )
