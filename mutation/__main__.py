"""Run response mutation testing against the acceptance suite.

    python -m mutation                       # every mutant
    python -m mutation --only CART-LINE-SPLIT ORDER-TOTAL-ROUNDING
    python -m mutation --criterion CART-01   # mutants aimed at one requirement
    python -m mutation --list                # show the catalogue

1. Starts a local proxy in front of the target API.
2. Baseline: runs the whole suite through the proxy, unmutated. It must pass
   (proves the proxy is transparent) and it records which test triggers which
   (operation, status) response.
3. For each mutant: runs only the tests that trigger its (operation, status),
   stopping at the first failure. Failure = killed; all pass = survived; the
   mutant never changed a response = not exercised.
4. Writes reports/mutation.json and reports/mutation.md. The traceability
   matrix picks up mutation.json on the next suite run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from traceability.model import load

from .mutants import CATALOGUE
from .proxy import MutatingProxy

# Mutants written independently (see mutation/AUTHORING_PROMPT.md) register themselves on import.
if (Path(__file__).parent / "mutants_external.py").exists():
    from . import mutants_external  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = "https://api.practicesoftwaretesting.com"
KILLED, SURVIVED, NOT_EXERCISED, NO_TESTS = "killed", "survived", "not exercised", "no tests"


def run_pytest(proxy_url: str, tests: list[str], workdir: Path, stop_first: bool) -> tuple[int, Path]:
    junit = workdir / f"junit-{time.monotonic_ns()}.xml"
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        *tests,
        "--base-url",
        proxy_url,
        "-q",
        "-p",
        "no:cacheprovider",
        "-m",
        "not xfail",  # known-defect tests are expected to fail; they cannot kill anything
        "--junitxml",
        str(junit),
        "--trace-report-dir",
        str(workdir / "trace"),
    ]
    if stop_first:
        cmd.append("-x")
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"}  # inner runs: no job-summary spam
    env["PYTHONIOENCODING"] = "utf-8"
    # check=False: a failing inner run is a result (killed mutant), not an error; the exit code is read below.
    proc = subprocess.run(
        cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, check=False
    )
    if proc.returncode not in (0, 1):
        sys.stderr.write(proc.stdout[-3000:] + proc.stderr[-3000:])
    return proc.returncode, junit


def first_failure(junit: Path) -> tuple[str | None, str | None]:
    """(nodeid-ish name, 'assertion' | 'setup error') of the first failing test case."""
    if not junit.exists():
        return None, None
    for case in ET.parse(junit).getroot().iter("testcase"):
        for kind, label in (("failure", "assertion"), ("error", "setup error")):
            if case.find(kind) is not None:
                return f"{case.get('classname', '').replace('.', '/')}.py::{case.get('name')}", label
    return None, None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m mutation", description=__doc__.split("\n\n")[0])
    ap.add_argument("--base-url", default=DEFAULT_TARGET)
    ap.add_argument("--only", nargs="+", metavar="MUTANT_ID")
    ap.add_argument("--criterion", help="only mutants whose criterion id starts with this")
    ap.add_argument("--list", action="store_true", help="list the catalogue and exit")
    ap.add_argument(
        "--baseline-only",
        action="store_true",
        help="run only the baseline and write observed_responses.md (input for mutant authors)",
    )
    ap.add_argument("--report-dir", default=str(ROOT / "reports"))
    args = ap.parse_args(argv)

    mutants = [
        m
        for m in CATALOGUE
        if (not args.only or m.id in args.only) and (not args.criterion or m.criterion.startswith(args.criterion))
    ]
    if args.list:
        for m in mutants:
            print(f"{m.id:<30} {m.criterion:<12} {m.operation} [{m.status}]  {m.description}")
        return 0
    if not mutants and not args.baseline_only:
        print("no mutants selected", file=sys.stderr)
        return 2

    proxy = MutatingProxy(args.base_url).start()
    print(f"proxy {proxy.url} -> {args.base_url}")
    results = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            print("baseline: full suite through the proxy, no mutant ...", flush=True)
            started = time.monotonic()
            code, _ = run_pytest(proxy.url, ["acceptance"], work, stop_first=False)
            if code != 0:
                print("baseline failed: the suite must pass unmutated before mutants mean anything", file=sys.stderr)
                return 2
            print(f"baseline passed in {time.monotonic() - started:.0f}s")
            observed = {test: set(ops) for test, ops in proxy.state.observed.items()}
            write_observed(Path(args.report_dir), args.base_url, observed, proxy.state.samples)
            print(f"observed responses: {Path(args.report_dir) / 'observed_responses.md'}")
            if args.baseline_only:
                return 0
            # criterion -> its own tests, from the baseline's traceability matrix
            trace = json.loads((work / "trace" / "traceability.json").read_text(encoding="utf-8"))
            own_tests = {
                c["id"]: {t["nodeid"] for t in c["tests"]} for r in trace["requirements"] for c in r["criteria"]
            }

            for i, m in enumerate(mutants, 1):
                own = own_tests.get(m.criterion, set())
                # The criterion's own tests run first, so a kill shows whether *they* catch the fault,
                # not just whether some other test happens to trip over it.
                tests = sorted(
                    (t for t, ops in observed.items() if (m.operation, m.status) in ops),
                    key=lambda t: (t not in own, t),
                )
                entry = {
                    "id": m.id,
                    "criterion": m.criterion,
                    "operation": m.operation,
                    "status": m.status,
                    "description": m.description,
                    "tests_run": len(tests),
                    "applied": 0,
                    "killed_by": None,
                    "kill_kind": None,
                    "own_test_killed": None,
                }
                if not tests:
                    entry["result"] = NO_TESTS
                else:
                    proxy.activate(m)
                    code, junit = run_pytest(proxy.url, tests, work, stop_first=True)
                    proxy.activate(None)
                    entry["applied"] = proxy.state.applied
                    if code == 1:
                        entry["result"] = KILLED
                        entry["killed_by"], entry["kill_kind"] = first_failure(junit)
                        entry["own_test_killed"] = entry["killed_by"] in own
                    elif code == 0:
                        entry["result"] = SURVIVED if entry["applied"] else NOT_EXERCISED
                    else:
                        entry["result"] = f"error (pytest exit {code})"
                results.append(entry)
                print(
                    f"[{i}/{len(mutants)}] {entry['result'].upper():<14} {m.id:<30} {m.criterion}"
                    + (
                        f"  <- {entry['killed_by']} ({entry['kill_kind']}"
                        + ("" if entry["own_test_killed"] else ", NOT the criterion's own test")
                        + ")"
                        if entry["killed_by"]
                        else ""
                    ),
                    flush=True,
                )
    finally:
        proxy.stop()

    write_reports(Path(args.report_dir), args.base_url, results)
    counts = Counter(r["result"] for r in results)
    scored = counts[KILLED] + counts[SURVIVED]
    print(
        f"\nmutation score: {counts[KILLED]}/{scored} killed"
        + "".join(f", {n} {k}" for k, n in counts.items() if k not in (KILLED, SURVIVED))
    )
    print(f"report: {Path(args.report_dir) / 'mutation.md'}")
    return 1 if counts[SURVIVED] else 0


REDACT = {"access_token", "password"}


def _sample(value, depth=0):
    """Shrink a response body to a readable sample: two list items, short strings, secrets redacted."""
    if isinstance(value, dict):
        return {k: ("<redacted>" if k in REDACT else _sample(v, depth + 1)) for k, v in value.items()}
    if isinstance(value, list):
        return [_sample(v, depth + 1) for v in value[:2]] + ([f"... {len(value) - 2} more"] if len(value) > 2 else [])
    if isinstance(value, str) and len(value) > 60:
        return value[:60] + "..."
    return value


def write_observed(out: Path, target: str, observed: dict[str, set], samples: dict | None = None) -> None:
    """What the deployed system actually returned during the baseline, per (operation, status).

    Mutant authors need this rather than the spec: a mutant only fires on a status that
    really occurs, and the deployed system does not always return what the spec documents.
    """
    spec = json.loads((ROOT / "specs" / "openapi.json").read_text(encoding="utf-8"))["paths"]
    tests_per: dict[tuple, set] = {}
    for test, pairs in observed.items():
        for pair in pairs:
            tests_per.setdefault(pair, set()).add(test)

    def documented(operation: str, status: int) -> str:
        method, template = operation.split(" ", 1)
        responses = spec.get(template, {}).get(method.lower(), {}).get("responses")
        if responses is None:
            return "no (operation not in spec)"
        return "yes" if str(status) in responses else f"**no** (spec documents {', '.join(responses)})"

    rows = sorted(tests_per.items(), key=lambda kv: (kv[0][0].split(" ", 1)[1], kv[0][0], kv[0][1]))
    out.mkdir(parents=True, exist_ok=True)
    (out / "observed_responses.json").write_text(
        json.dumps(
            [
                {"operation": op, "status": st, "tests": len(t), "documented": documented(op, st).startswith("yes")}
                for (op, st), t in rows
            ],
            indent=2,
        ),
        encoding="utf-8",
    )
    lines = [
        "# Observed responses",
        "",
        (
            f"Every (operation, status) the acceptance suite triggered on {target} during the mutation baseline "
            f"({dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M UTC}). A mutant only fires on a pair listed here."
        ),
        "",
        "| Operation | Status | In the spec? | Tests that trigger it |",
        "|---|---:|---|---:|",
    ]
    lines += [f"| `{op}` | {st} | {documented(op, st)} | {len(t)} |" for (op, st), t in rows]
    if samples:
        lines += [
            "",
            "## Sample responses",
            "",
            (
                "The first response seen for each pair, shortened (two list items, long strings cut, secrets "
                "redacted). Use these for field names and shapes: they are what the system really returns."
            ),
            "",
        ]
        for (op, st), _ in rows:
            headers, body = samples.get((op, st), ({}, None))
            lines += [
                f"### `{op}` {st}",
                "",
                f"Content-Type: `{headers.get('Content-Type', '(none)')}`",
                "",
                "```json",
                json.dumps(_sample(body), indent=2, ensure_ascii=False) if body is not None else "(empty body)",
                "```",
                "",
            ]
    (out / "observed_responses.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _verdict(r: dict) -> str:
    if r["result"] != KILLED:
        return r["result"]
    return ("killed" if r["own_test_killed"] else "killed by another criterion's test") + (
        "" if r["kill_kind"] == "assertion" else f", via {r['kill_kind']}"
    )


def write_reports(out: Path, target: str, results: list[dict]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    finished = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC")
    per_criterion: dict[str, Counter] = {}
    for r in results:
        per_criterion.setdefault(r["criterion"], Counter())[r["result"]] += 1
    data = {
        "target": target,
        "finished_at": finished,
        "mutants": results,
        "criteria": {c: dict(n) for c, n in per_criterion.items()},
    }
    (out / "mutation.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

    header, requirements = load(ROOT / "specs" / "acceptance_criteria.yaml")
    counts = Counter(r["result"] for r in results)
    lines = [
        f"# Mutation testing: {header.get('system', '')}",
        "",
        f"**Target:** {target} · **Run:** {finished}",
        "",
        (
            f"**{counts[KILLED]} of {counts[KILLED] + counts[SURVIVED]} mutants killed.** "
            "A surviving mutant is a fault the acceptance suite would let through."
        ),
        "",
    ]
    survivors = [
        r for r in results if r["result"] != KILLED or not r["own_test_killed"] or r["kill_kind"] != "assertion"
    ]
    if survivors:
        lines += [
            "## Needs attention",
            "",
            "Survivors, plus kills that did not come from an assertion in the criterion's own tests.",
            "",
            "| Mutant | Criterion | Result | Fault |",
            "|---|---|---|---|",
        ]
        lines += [f"| `{r['id']}` | {r['criterion']} | {_verdict(r)} | {r['description']} |" for r in survivors]
        lines.append("")
    lines += ["## By criterion", "", "| Criterion | Mutants | Killed | Killed by |", "|---|---:|---:|---|"]
    by_crit = {}
    for r in results:
        by_crit.setdefault(r["criterion"], []).append(r)
    for req in requirements:
        for c in req.criteria:
            rs = by_crit.get(c.id, [])
            killers = "<br>".join(
                f"`{r['id']}`: `{(r['killed_by'] or '').split('/')[-1]}` ({_verdict(r)})"
                for r in rs
                if r["result"] == KILLED
            )
            lines.append(
                f"| **{c.id}** {c.text[:90]}{'…' if len(c.text) > 90 else ''} | {len(rs) or '—'} | "
                f"{sum(r['result'] == KILLED for r in rs)} | {killers} |"
            )
    (out / "mutation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
