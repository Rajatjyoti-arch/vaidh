"""Scores a saved investigation and claim verdicts against the research reference. Evaluation only.

Matching rules, all mechanical:
- evidence coverage: a reference passage is covered when a cited span has the same document and source version
  and overlaps at least MIN_OVERLAP of the reference passage's characters.
- reference documents found: a valid span is cited from the same document and version, whatever the passage. Added
  after the first final run, because runs often quoted another passage of the right judgment. Supplementary only.
- required finding addressed: at least one of the finding's reference passages is covered AND some single text
  block (one finding, one competing interpretation, the answer, the offered-passage verdict, the missing evidence
  or the next steps) contains at least MIN_KEYWORDS of the finding's content words and numbers. Keywords are taken
  from the reference file at run time. Negation is not detected, which is the main limit of this rule.
- competing evidence: the same coverage rule over passages whose reference role names a qualification, competing
  view, illustration, requirement, assertion or lack of proof.
- citation edge: a link with the same from and to documents that is marked resolved.
- rejected findings are ignored everywhere; uncertain ones count for coverage but are not published claims.
- supported published claim: an accepted finding with a valid cited span whose text shares at least
  MIN_SUPPORT of the statement's content words.
- valid offsets: the span lies inside the named source version and any quoted text equals that slice.
"""

from __future__ import annotations

import json
import random
import re

from .. import config, data

MIN_OVERLAP = 0.5
MIN_KEYWORDS = 0.35
MIN_SUPPORT = 0.3
_ROLE_WORDS = ("qualification", "competing", "illustration", "requirement", "assertion", "not proof")
_DROPPED = {"rejected", "dropped", "withdrawn", "removed"}
_STOP = set(
    "a an and any are as at be by can do does for from has have if in into is it its no not of on or "
    "that the their this those to was were which while who with without".split()
)


_development: dict | None = None


def use_development_set(content: dict) -> None:
    """Score against the practice questions of experiments/cases/research_dev.json instead of the supplied reference."""
    global _development
    _development = {
        "questions": content["questions"],
        "evidence": content["evidence"],
        "texts": {(d["document_id"], d["version"]): d["text"] for q in content["questions"] for d in q["documents"]},
    }


def _reference() -> dict:
    if _development:
        return _development
    return json.loads((config.DATA_DIR / "research" / "reference_evidence.json").read_text())


def _question(question_id: str) -> dict:
    return next(q for q in _reference()["questions"] if q["question_id"] == question_id)


def _source(document_id: str, version: str) -> str | None:
    if _development and (document_id, version) in _development["texts"]:
        return _development["texts"][(document_id, version)]
    try:
        if version in ("clean_v1", "rag_plain", "rag_metadata"):
            return data.source_text(document_id, version)
        return next(
            (d["text"] for d in data.read_jsonl("story/documents.jsonl") if d["document_id"] == document_id and d["version"] == version),
            None,
        )
    except (KeyError, OSError):
        return None


def _spans(value) -> list[dict]:
    """Every cited span anywhere inside a value."""
    if isinstance(value, dict):
        if "document_id" in value and "start" in value and "end" in value:
            return [value]
        return [s for v in value.values() for s in _spans(v)]
    return [s for v in value for s in _spans(v)] if isinstance(value, list) else []


def _text(value) -> str:
    if isinstance(value, dict):
        return " ".join(_text(v) for k, v in value.items() if k not in ("evidence", "strongest_evidence"))
    if isinstance(value, list):
        return " ".join(_text(v) for v in value)
    return value if isinstance(value, str) else ""


def _keywords(text: str) -> set[str]:
    return {
        w if w.isdigit() else w[:6]
        for w in re.findall(r"[a-z0-9]+", text.lower().replace(",", ""))
        if w not in _STOP and (len(w) > 2 or w.isdigit())
    }


def _share(wanted: str, text: str) -> float:
    words = _keywords(wanted)
    return len(words & _keywords(text)) / len(words) if words else 0.0


def _valid(span: dict) -> bool:
    text = _source(str(span.get("document_id")), str(span.get("source_version")))
    start, end = span.get("start"), span.get("end")
    if text is None or not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end <= len(text):
        return False
    return not span.get("text") or span["text"] == text[start:end]


def _covered(reference: dict, spans: list[dict]) -> bool:
    for span in spans:
        if (span.get("document_id"), span.get("source_version")) != (reference["document_id"], reference["source_version"]) or not _valid(
            span
        ):
            continue
        try:
            overlap = min(span["end"], reference["end"]) - max(span["start"], reference["start"])
        except TypeError:
            continue
        if overlap >= MIN_OVERLAP * (reference["end"] - reference["start"]):
            return True
    return False


def _document(reference: dict) -> tuple[str, str]:
    return reference["document_id"], reference["source_version"]


def score_investigation(question_id: str, investigation: dict) -> dict:
    """Metrics are (numerator, denominator) pairs; a zero denominator means not applicable."""
    investigation = investigation if isinstance(investigation, dict) else {}
    question, evidence = _question(question_id), {e["evidence_id"]: e for e in _reference()["evidence"]}
    findings = [f for f in investigation.get("findings") or [] if isinstance(f, dict)]
    surfaced = [f for f in findings if str(f.get("status", "")).lower() not in _DROPPED]
    published = [f for f in surfaced if str(f.get("status", "accepted")).lower() == "accepted"]
    spans = _spans([surfaced, investigation.get("competing_interpretations"), investigation.get("offered_passage_verdict")])

    blocks = [_text(f) for f in surfaced]
    blocks += [_text(c) for c in investigation.get("competing_interpretations") or []]
    blocks += [_text(investigation.get(k)) for k in ("answer", "offered_passage_verdict", "missing_evidence", "next_steps")]
    blocks = [b for b in blocks if b.strip()]

    needed = list(dict.fromkeys(i for item in question["required_findings"] + question["checked_claims"] for i in item["evidence_ids"]))
    covered = [i for i in needed if _covered(evidence[i], spans)]
    competing = [i for i in needed if any(w in evidence[i]["role_in_reference"] for w in _ROLE_WORDS)]

    addressed = []
    for item in question["required_findings"]:
        if not any(_covered(evidence[i], spans) for i in item["evidence_ids"]):
            continue
        if any(_share(item["finding"], block) >= MIN_KEYWORDS for block in blocks):
            addressed.append(item["id"])

    links = [c for c in investigation.get("citation_links") or [] if isinstance(c, dict) and c.get("resolved")]
    pairs = {(c.get("from_document_id"), c.get("to_document_id")) for c in links}
    edges = [(e["from"], e["to"]) for e in question["citation_edges"]]

    supported = 0
    for finding in published:
        quoted = [
            _source(str(s["document_id"]), str(s.get("source_version")))[s["start"] : s["end"]]
            for s in _spans(finding.get("evidence"))
            if _valid(s)
        ]
        if not quoted:
            continue
        statement = str(finding.get("statement", ""))
        supported += _share(statement, " ".join(quoted)) >= MIN_SUPPORT

    return {
        "question_id": question_id,
        "evidence_coverage": (len(covered), len(needed)),
        "reference_documents_found": (
            len({_document(evidence[i]) for i in needed} & {(s.get("document_id"), s.get("source_version")) for s in spans if _valid(s)}),
            len({_document(evidence[i]) for i in needed}),
        ),
        "required_findings": (len(addressed), len(question["required_findings"])),
        "competing_evidence": (len([i for i in competing if i in covered]), len(competing)),
        "citation_edges": (len([e for e in edges if e in pairs]), len(edges)),
        "supported_claims": (supported, len(published)),
        "valid_offsets": (sum(map(_valid, spans)), len(spans)),
        "missed_evidence": [i for i in needed if i not in covered],
        "missed_findings": [f["id"] for f in question["required_findings"] if f["id"] not in addressed],
        "other_resolved_links": len(pairs - set(edges)),
        "missing_evidence_listed": len(investigation.get("missing_evidence") or []),
    }


def claims_for(question_id: str, seed: int = 0) -> list[str]:
    """Claim texts only, shuffled, with no labels."""
    claims = [c["claim"] for c in _question(question_id)["checked_claims"]]
    random.Random(f"{question_id}:{seed}").shuffle(claims)
    return claims


def score_claims(question_id: str, verdicts: list[dict]) -> dict:
    """A claim is accepted only on the verdict 'accepted'. A missing verdict counts as not accepted."""
    given = {v.get("claim"): v.get("verdict") for v in verdicts or [] if isinstance(v, dict)}
    claims = _question(question_id)["checked_claims"]
    good = [given.get(c["claim"]) for c in claims if c["label"] == "supported"]
    bad = [given.get(c["claim"]) for c in claims if c["label"] != "supported"]
    return {
        "question_id": question_id,
        "false_acceptance": (sum(v == "accepted" for v in bad), len(bad)),
        "false_rejection": (sum(v != "accepted" for v in good), len(good)),
        "uncertain": (sum(v == "uncertain" for v in good + bad), len(claims)),
        "unjudged": (sum(v is None for v in good + bad), len(claims)),
    }
