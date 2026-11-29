"""Requirements model: load acceptance criteria and roll test outcomes up to them."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

# Worst outcome wins when a test reports more than once (setup/call/teardown).
OUTCOME_SEVERITY = ["passed", "skipped", "xfailed", "not run", "xpassed", "failed", "error"]

# Criterion statuses, in display order.
PASSING = "passing"
FAILING = "failing"
KNOWN_DEFECT = "known defect"
SKIPPED = "skipped"
NOT_RUN = "not run"
UNCOVERED = "uncovered"


@dataclass
class Criterion:
    id: str
    text: str
    requirement_id: str
    tests: dict[str, str] = field(default_factory=dict)  # nodeid (or external check) -> outcome
    verified_by: str | None = None  # an external tool (e.g. "k6") instead of pytest

    @property
    def status(self) -> str:
        if not self.tests:
            return UNCOVERED
        outcomes = set(self.tests.values())
        if outcomes & {"failed", "error", "xpassed"}:
            return FAILING
        if outcomes == {"not run"}:
            return NOT_RUN
        if "xfailed" in outcomes:
            return KNOWN_DEFECT
        if outcomes <= {"skipped", "not run"}:
            return SKIPPED
        return PASSING


@dataclass
class Requirement:
    id: str
    title: str
    source: str
    notes: str
    criteria: list[Criterion]
    verified_by: str | None = None


class RequirementsError(ValueError):
    pass


def load(path: Path) -> tuple[dict, list[Requirement]]:
    """Load and validate the requirements file. Returns (header, requirements)."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RequirementsError(f"requirements file not found: {path}") from None

    problems: list[str] = []
    seen: set[str] = set()
    requirements: list[Requirement] = []
    for r in raw.get("requirements") or []:
        rid = r.get("id")
        if not rid:
            problems.append(f"requirement without id: {r!r}")
            continue
        if rid in seen:
            problems.append(f"duplicate id {rid}")
        seen.add(rid)
        criteria = []
        for c in r.get("criteria") or []:
            cid = c.get("id", "")
            if not cid.startswith(f"{rid}."):
                problems.append(f"criterion {cid!r} must be prefixed with its requirement id '{rid}.'")
            if cid in seen:
                problems.append(f"duplicate id {cid}")
            seen.add(cid)
            if not (c.get("text") or "").strip():
                problems.append(f"criterion {cid} has no text")
            criteria.append(
                Criterion(
                    id=cid,
                    text=" ".join(c.get("text", "").split()),
                    requirement_id=rid,
                    verified_by=r.get("verified_by"),
                )
            )
        if not criteria:
            problems.append(f"requirement {rid} has no acceptance criteria")
        requirements.append(
            Requirement(
                id=rid,
                title=r.get("title", ""),
                source=r.get("source", ""),
                notes=" ".join((r.get("notes") or "").split()),
                criteria=criteria,
                verified_by=r.get("verified_by"),
            )
        )
    if problems:
        raise RequirementsError(f"{path}:\n  " + "\n  ".join(problems))
    header = {k: v for k, v in raw.items() if k != "requirements"}
    return header, requirements


def worst(a: str | None, b: str) -> str:
    if a is None:
        return b
    return max(a, b, key=OUTCOME_SEVERITY.index)
