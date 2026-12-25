#!/usr/bin/env python3
"""Traceability check: reglament → specs → contract.

Checks:
1. every §N.M reference in the current specs, added or modified requirements in live change
   deltas, the PRD and the contract points to a clause of the reglament edition in force;
2. each current, added or modified requirement cites a clause or owner decision (D-NN);
3. every error code from ErrorCode in the contract is mapped to a reglament clause or marked as
   technical (the table in the ErrorCode description);
4. every error code mentioned in the specs exists in the contract, and vice versa — every
   non-technical contract code is covered by at least one scenario.

Run: python3 tools/check_refs.py  (standard library only)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools.reglament import active_text, points  # noqa: E402

SPECS = sorted((ROOT / "openspec" / "specs").glob("*/spec.md"))
CHANGES = ROOT / "openspec" / "changes"
CONTRACT = ROOT / "api" / "openapi.yaml"
PRD = ROOT / "docs" / "product" / "PRD.md"
DECISIONS = ROOT / "docs" / "product" / "owner-decisions.md"


def cited(text: str) -> set[str]:
    out = set()
    for m in re.finditer(r"§\s?(\d+(?:\.\d+)?)(?:\s?[–-]\s?(\d+(?:\.\d+)?))?", text):
        a, b = m.group(1), m.group(2)
        out.add(a)
        if b and "." in a and "." in b and a.split(".")[0] == b.split(".")[0]:
            for i in range(int(a.split(".")[1]), int(b.split(".")[1]) + 1):
                out.add(f"{a.split('.')[0]}.{i}")
        elif b:
            out.add(b)
    return out


def check_requirements(path: Path, text: str, decisions: set[str], errors: list[str]) -> None:
    for block in re.split(r"^### Requirement: ", text, flags=re.M)[1:]:
        title, _, body = block.partition("\n")
        head = body.split("#### Scenario", 1)[0]
        refs = set(re.findall(r"D-\d+", head))
        if not cited(head) and not refs:
            errors.append(f"{path}: requirement «{title}» has no reglament or owner decision reference")
        for decision in sorted(refs - decisions):
            errors.append(f"{path}: «{title}» references a missing {decision}")


def main() -> int:
    reg_id, reg_text = active_text()
    valid = points(reg_text)
    decisions_text = DECISIONS.read_text(encoding="utf-8")
    decisions = set(re.findall(r"\|\s*(D-\d+)\s*\|", decisions_text)) | set(
        re.findall(r"^\s*-\s+\*\*(D-\d+)\.", decisions_text, re.M)
    )
    errors: list[str] = []

    contract = CONTRACT.read_text(encoding="utf-8")
    deltas = sorted(CHANGES.glob("*/specs/*/spec.md"))
    delta_requirements: dict[Path, str] = {}
    for path in deltas:
        if path.relative_to(CHANGES).parts[0] == "archive":
            continue
        requirements = []
        sections = re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)[1:]
        for section in sections:
            heading, _, body = section.partition("\n")
            if heading.strip() in ("ADDED Requirements", "MODIFIED Requirements"):
                requirements.append(body)
        delta_requirements[path] = "\n".join(requirements)

    documents = {path: path.read_text(encoding="utf-8") for path in [*SPECS, PRD]}
    for path, text in {**documents, CONTRACT: contract, **delta_requirements}.items():
        for ref in sorted(cited(text) - valid):
            errors.append(f"{path.relative_to(ROOT)}: §{ref} is not in {reg_id}")
    for path, text in delta_requirements.items():
        check_requirements(path.relative_to(ROOT), text, decisions, errors)

    spec_codes: set[str] = set()
    for spec in SPECS:
        text = documents[spec]
        spec_codes |= set(re.findall(r"`\d{3} ([A-Z_]+)`", text))
        check_requirements(spec.relative_to(ROOT), text, decisions, errors)

    enum = re.search(r"ErrorCode:\n(?:.*\n)*?\s+enum:\n((?:\s+- [A-Z_]+\n)+)", contract)
    codes = re.findall(r"- ([A-Z_]+)", enum.group(1)) if enum else []
    mapping = dict(re.findall(r"-\s+([A-Z_]+):\s*(.+)", contract))
    technical = {c for c, v in mapping.items() if v.strip() == "technical"}
    for code in codes:
        if code not in mapping:
            errors.append(f"api/openapi.yaml: code {code} is not mapped to a reglament clause")
        elif code not in technical and not cited(mapping[code]) and not re.search(r"D-\d+", mapping[code]):
            errors.append(f"api/openapi.yaml: code {code}: «{mapping[code]}» — no § reference")
    for code in sorted(spec_codes - set(codes)):
        errors.append(f"openspec: code {code} is in a scenario but not in the contract")
    for code in sorted(set(codes) - technical - spec_codes):
        errors.append(f"api/openapi.yaml: code {code} is not covered by any OpenSpec scenario")

    for e in errors:
        print("ERROR:", e)
    print(f"{reg_id}: clauses {len(valid)}; specs {len(SPECS)}; deltas {len(delta_requirements)}; "
          f"error codes {len(codes)}; trace errors {len(errors)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
