"""Render the traceability matrix as JSON (for tools) and Markdown (for people)."""

from __future__ import annotations

from collections import Counter

from .model import FAILING, KNOWN_DEFECT, NOT_RUN, PASSING, SKIPPED, UNCOVERED, Requirement

STATUS_ORDER = [PASSING, FAILING, KNOWN_DEFECT, SKIPPED, NOT_RUN, UNCOVERED]
BADGE = {
    PASSING: "✅ passing",
    FAILING: "❌ failing",
    KNOWN_DEFECT: "🐞 known defect",
    SKIPPED: "⏭️ skipped",
    NOT_RUN: "⚪ not run",
    UNCOVERED: "⚠️ uncovered",
}


def status_counts(requirements: list[Requirement]) -> Counter:
    return Counter(c.status for r in requirements for c in r.criteria)


def to_json(header: dict, meta: dict, requirements: list[Requirement]) -> dict:
    return {
        **header,
        **meta,
        "summary": {s: status_counts(requirements).get(s, 0) for s in STATUS_ORDER},
        "requirements": [
            {
                "id": r.id,
                "title": r.title,
                "source": r.source,
                "verified_by": r.verified_by,
                "notes": r.notes or None,
                "criteria": [
                    {
                        "id": c.id,
                        "text": c.text,
                        "status": c.status,
                        "tests": [{"nodeid": n, "outcome": o} for n, o in sorted(c.tests.items())],
                    }
                    for c in r.criteria
                ],
            }
            for r in requirements
        ],
    }


def _short(nodeid: str) -> str:
    return nodeid.split("/")[-1]


def _mutation_cell(mutation: dict | None, cid: str) -> str:
    counts = (mutation or {}).get("criteria", {}).get(cid)
    if not counts:
        return "—"
    killed, survived = counts.get("killed", 0), counts.get("survived", 0)
    other = sum(counts.values()) - killed - survived
    cell = f"{killed}/{killed + survived} killed"
    return cell + (f" ({other} not exercised)" if other else "") + (" ⚠️" if survived else "")


def to_markdown(header: dict, meta: dict, requirements: list[Requirement], mutation: dict | None = None) -> str:
    counts = status_counts(requirements)
    total = sum(counts.values())
    out = [f"# Acceptance traceability: {header.get('system', '')}".rstrip(": "), ""]
    facts = [f"**Target:** {meta['target']}" if meta.get("target") else None, f"**Run:** {meta['finished_at']}"]
    out += [" · ".join(f for f in facts if f), ""]
    if meta.get("external"):
        out += [f"**External evidence:** {meta['external']}", ""]
    out.append(
        f"**{counts.get(PASSING, 0)} of {total} acceptance criteria passing.** "
        + ", ".join(f"{counts[s]} {s}" for s in STATUS_ORDER[1:] if counts.get(s))
    )
    if mutation:
        out += [
            "",
            (
                f"Mutation column: from `python -m mutation` run of {mutation.get('finished_at')} "
                f"(not this run). It shows how many injected faults aimed at the criterion the tests caught."
            ),
        ]
    out += ["", "| Requirement | Criteria | " + " | ".join(s.capitalize() for s in STATUS_ORDER) + " |"]
    out.append("|---|---:|" + "---:|" * len(STATUS_ORDER))
    for r in requirements:
        rc = Counter(c.status for c in r.criteria)
        cells = " | ".join(str(rc.get(s, 0) or "") for s in STATUS_ORDER)
        out.append(f"| [{r.id}](#{r.id.lower()}) {r.title} | {len(r.criteria)} | {cells} |")

    for r in requirements:
        verified = f" · verified by **{r.verified_by}**" if r.verified_by else ""
        out += ["", f"## {r.id}", "", f"**{r.title}** · source: `{r.source}`{verified}"]
        if r.notes:
            out += ["", f"> {r.notes}"]
        mut = mutation is not None
        out += [
            "",
            "| Criterion | Status | Tests |" + (" Mutation |" if mut else ""),
            "|---|---|---|" + ("---|" if mut else ""),
        ]
        for c in r.criteria:
            tests = "<br>".join(f"`{_short(n)}` ({o})" for n, o in sorted(c.tests.items())) or "none"
            out.append(
                f"| **{c.id}** {c.text} | {BADGE[c.status]} | {tests} |"
                + (f" {_mutation_cell(mutation, c.id)} |" if mut else "")
            )
    return "\n".join(out) + "\n"


def terminal_lines(requirements: list[Requirement]) -> list[str]:
    counts = status_counts(requirements)
    total = sum(counts.values())
    lines = [
        f"{counts.get(PASSING, 0)}/{total} acceptance criteria passing"
        + "".join(f", {counts[s]} {s}" for s in STATUS_ORDER[1:] if counts.get(s))
    ]
    for r in requirements:
        for c in r.criteria:
            if c.status != PASSING:
                lines.append(f"  {c.status.upper():<13} {c.id}")
    return lines
