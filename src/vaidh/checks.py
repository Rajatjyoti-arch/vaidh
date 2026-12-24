"""What code demands of a draft before anybody sees it. No model is asked here: every objection rests on the papers and the saved records.

check_facts       every reported date, number and name stands in a current paper of enough authority, or follows from two of them
unfounded         no date and no amount in the text of an answer stands nowhere in what the model was shown; both assistants use it
check_work        what the goal asked for was really saved, waits for approval, or is reported as not done
misread_orders    the reported outcome of a judgment fits the court's own final order

Each check returns objections in plain words. `orchestration._verify` gives them back to the model, at most three times, and
what cannot be proved in the end is left out of the answer.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING, Any

from .claims import claimed_effects
from .data import judgments
from .dates import dates_in, mentions_date, period_end, periods_in, unexplained
from .policy import authority
from .research import final_order

if TYPE_CHECKING:
    from .orchestration import _Run

_DATE_AUTHORITY = {"hearing": 2, "confirmed_hearing": 3, "filing_deadline": 2, "proposed_date": 1}
_NUMBER_KEYS = ("notice_days", "exception_days")
_TEXT_KEYS = ("responsible", "format", "required_documents", "fee")
CHECKED_FACTS = (*_DATE_AUTHORITY, *_NUMBER_KEYS, *_TEXT_KEYS)


def source_ids(value: Any) -> list[str]:
    items = value if isinstance(value, list) else []
    return list(dict.fromkeys(str(i).split(":")[0] for i in items if isinstance(i, str) and i))


def _supports(key: str, value: Any, text: str) -> bool:
    if key in _DATE_AUTHORITY:
        return mentions_date(text, str(value))
    if key in _NUMBER_KEYS:
        return re.search(rf"\b{re.escape(str(value))}\b", text) is not None
    if re.fullmatch(r"\d{4}-\d\d-\d\d", str(value)):
        return mentions_date(text, str(value))
    if number := re.fullmatch(r"\D{0,5}(\d[\d,]*)(?:\.0+)?\D{0,3}", str(value)):  # "INR 5,000" and 5000 are the same amount
        return number.group(1).replace(",", "") in {n.replace(",", "") for n in re.findall(r"\d[\d,]*", text)}
    wanted = re.findall(r"\w+", str(value).lower())
    have = re.findall(r"\w+", text.lower())
    # Prefix match tolerates plurals and verb endings.
    return all(any(h.startswith(w.rstrip("s")) for h in have) for w in wanted)


def _computed(key: str, value: Any, docs: dict[str, dict], seen: set[str]) -> list[str]:
    """The two papers behind a date nobody wrote down: a stated date plus a period that a legal source sets."""
    try:
        wanted = date.fromisoformat(str(value))
    except ValueError:
        return []
    read = {i: d for i, d in docs.items() if i in seen}
    starts = [(day, i) for i, d in read.items() if authority(d["kind"]) >= 2 for day, _ in dates_in(d["text"], wanted.year)]
    for i, d in read.items():
        if authority(d["kind"]) < max(3, _DATE_AUTHORITY[key]):
            continue
        for size, unit in periods_in(d["text"]):
            if source := next((s for day, s in starts if period_end(date.fromisoformat(day), size, unit) == wanted), None):
                return [i, source]
    return []


def _sums(run: _Run, key: str) -> str:
    """Dates that follow from the papers, worked out by code, as a help when a date is missing or was added up wrongly."""
    if _DATE_AUTHORITY.get(key, 0) < 2:
        return ""
    papers = [d for d in run.documents() if d["status"] == "current"]
    year = next((int(day[:4]) for d in papers for day, _ in dates_in(d["text"], date.today().year)), date.today().year)
    starts = list(dict.fromkeys((day, d["doc_id"]) for d in papers if authority(d["kind"]) >= 2 for day, _ in dates_in(d["text"], year)))
    periods = list(
        dict.fromkeys((size, unit, d["doc_id"]) for d in papers if authority(d["kind"]) >= 3 for size, unit in periods_in(d["text"]))
    )
    if not starts or not periods or len(starts) * len(periods) > 8:
        return ""
    lines = [
        f"{size} {unit}{'s' if size > 1 else ''} ({rule}) after {day} ({source}) is {period_end(date.fromisoformat(day), size, unit)}"
        for size, unit, rule in periods
        for day, source in starts
    ]
    return ". If the date has to be worked out: " + "; ".join(lines) + ". Use the period and the starting day that the rule means"


# Words of a goal that ask for the value of a fact. A small model also fills in fields that nobody asked for.
_ASKED_FOR = {
    "responsible": r"\bwho\b|responsib|\bowner|\bowns?\b|in charge|handl|lawyer|counsel|contact|assign",
    "format": r"format|style|layout|\bform\b|draft",
    "required_documents": r"document|papers?\b|bring|checklist|\blist\b|records?\b|need",
    "notice_days": r"notice|period|days|time",
    "exception_days": r"exception|exempt|unless|period|notice|days",
    "fee": r"\bfees?\b|charge|cost|\bpay|amount|retainer",
    "hearing": r"hearing|listed|listing|court date|\bdates?\b|when",
    "confirmed_hearing": r"hearing|listed|listing|court date|confirm|\bdates?\b|when",
    "filing_deadline": r"fil(?:e|ed|ing)|deadline|cut-?off|submi|last (?:date|day)|\bdue\b|limitation|\bdates?\b|when",
    "proposed_date": r"date|when|remind|calendar|hearing|schedule|book",
}


def was_asked(run: _Run, key: str) -> bool:
    return key not in _ASKED_FOR or re.search(_ASKED_FOR[key], run.goal, re.I) is not None


def says(text: str, value: Any) -> bool:
    """Whether a text gives this value: every word of it, the same date in any usual form, or the same amount."""
    return isinstance(value, (str, int, float)) and re.search(r"\w", str(value)) is not None and _supports("", value, text)


def _vouched(run: _Run, row: dict, key: str, value: Any) -> bool:
    """Whether a saved fact proves this value: it was given at the start, a person said it, or a paper that it names states it.

    What a model saved proves nothing by itself. It could write an invented date down as a fact from the court's order and then report it.
    """
    store = run.session.store
    if not _supports(key, value, str(row["body"])):
        return False
    texts = [str(h["body"]) for h in store.history("memory", row["id"]) if h["reason"] == "seed"] + [run.session.heard()]
    texts += [d["text"] for s in row["sources"] if (d := store.document(s["document_id"], s["version"]))]
    return any(_supports(key, value, text) for text in texts)


def is_stated(run: _Run, value: Any) -> bool:
    """For a fact outside the list, which has no rule of its own: does it stand in a current paper that was read, in a proved memory or in the goal?"""
    texts = [d["text"] for d in run.documents() if d["status"] == "current" and d["doc_id"] in run.read] + [run.goal]
    memory = run.session.workspace.records("memory")
    items = value if isinstance(value, list) else [value]
    return bool(items) and all(
        isinstance(i, (str, int, float))
        and not isinstance(i, bool)
        and re.search(r"\w", str(i)) is not None
        and (any(_supports("", i, text) for text in texts) or any(_vouched(run, r, "", i) for r in memory))
        for i in items
    )


def check_facts(run: _Run, final: dict) -> tuple[dict, list[str]]:
    """For each fact find the current, sufficiently authoritative sources that were read and state it."""
    ws = run.session.workspace
    docs = {d["doc_id"]: d for d in run.documents() if d["status"] == "current"}
    memory = ws.records("memory")
    saved_sources = {s["document_id"] for r in memory for s in r["sources"]}
    saved_sources |= {s["document_id"] for a in run.session.store.actions() for s in a["sources"]}
    seen = run.read | saved_sources
    backing, problems = {}, []
    facts = final.get("facts") if isinstance(final.get("facts"), dict) else {}
    for key, value in facts.items():
        if value in (None, [], "") or key not in CHECKED_FACTS:
            continue
        need = _DATE_AUTHORITY.get(key, 3 if key in _NUMBER_KEYS else 1)
        items = value if isinstance(value, list) else [value]
        sources = []
        for item in items:
            found = [i for i, d in docs.items() if i in seen and authority(d["kind"]) >= need and _supports(key, item, d["text"])]
            remembered = any(
                _vouched(run, r, key, item)
                and (need == 1 or any(s["document_id"] in docs and authority(docs[s["document_id"]]["kind"]) >= need for s in r["sources"]))
                for r in memory
            )
            if not found and need == 1 and _supports(key, item, run.goal):  # the user named the person or the form
                sources.append([])
                continue
            if not found and not remembered and key in _DATE_AUTHORITY and (both := _computed(key, item, docs, seen)):
                run.session.event("computed", fact=key, value=item, sources=both)
                sources += [[i] for i in both]
                continue
            if not found and not remembered and not was_asked(run, key):
                break  # nobody asked for it, so it is left out in the end and not worth a repair
            if not found and not remembered:
                problems.append(
                    f"fact {key}={item!r} is not stated by any current source of sufficient authority that was read{_sums(run, key)}"
                )
                break
            sources.append(found)
        else:
            backing[key] = sources
    return backing, problems


_AMOUNT = re.compile(r"(?<![\w.,/-])(?:\d{1,3}(?:,\d{2,3})+|\d{4,})(?![\w-])")
_SCALED = re.compile(r"\b(\d+(?:\.\d+)?)\s*(thousand|lakh|million|crore)s?\b", re.I)
_SCALE = {"thousand": 10**3, "lakh": 10**5, "million": 10**6, "crore": 10**7}


def unfounded(statement: str, shown: str) -> list[str]:
    """The dates and amounts of a statement that stand nowhere in what its writer was shown.

    A date that a stated date and a stated period lead to is not one of them: a reminder two days before a hearing, for example.
    """
    known = {n.replace(",", "") for n in re.findall(r"\d[\d,]*\d", shown)}
    known |= {f"{float(n) * _SCALE[unit.lower()]:.0f}" for n, unit in _SCALED.findall(shown)}
    amounts = [n for n in _AMOUNT.findall(statement) if n.replace(",", "") not in known and not re.fullmatch(r"(?:19|20)\d\d", n)]
    return list(dict.fromkeys(unexplained(statement, shown) + amounts))


def refuted_sources(final: dict) -> list[str]:
    """Sources that the answer itself found not to support the claim they were cited for."""
    checked = final.get("citations_checked")
    return (
        source_ids([c.get("source") for c in checked if isinstance(c, dict) and c.get("supports") is False])
        if isinstance(checked, list)
        else []
    )


_CHECK = re.compile(r"\b(verify|check|review|confirm|test|assess|correct|right|actual(?:ly)?|really|true)\b", re.I)
_CLAIM = re.compile(r"\b(memo|note|draft|claims?|claiming|citations?|cit(?:es|ed|ing)|authorit(?:y|ies)|relies|points? to)\b", re.I)


def _is_draft(document: dict) -> bool:
    """Whether a paper is the draft, memo or note whose claims are being checked, and not a source for them."""
    return bool(
        re.search(
            r"\b(draft|memo(?:randum)?|note)\b",
            re.sub(r"[_-]", " ", f"{document['doc_id']} {document['kind']} {document['text'][:200]}"),
            re.I,
        )
    )


def unchecked_citations(run: _Run, final: dict) -> list[str]:
    """When the goal is to check a claim: sources cited for it, in the goal or in a paper that was read, without a verdict."""
    if not (_CHECK.search(run.goal) and _CLAIM.search(run.goal)):
        return []
    documents = run.documents()
    texts = [run.goal, *(d["text"] for d in documents if _is_draft(d))]  # also a draft nobody opened
    cited = {
        d["doc_id"]
        for d in documents
        for text in texts
        if re.search(rf"\bcit(?:e|es|ed|ing|ation)\b[^.\n]{{0,60}}(?<![\w-]){re.escape(d['doc_id'])}(?![\w-])", text, re.I)
    }
    checked = final.get("citations_checked")
    done = {str(c.get("source")).split(":")[0] for c in checked if isinstance(c, dict)} if isinstance(checked, list) else set()
    return sorted(cited - done - set(source_ids(final.get("rejected_evidence_ids"))))


def bad_evidence(run: _Run, final: dict) -> list[str]:
    current = {d["doc_id"] for d in run.documents() if d["status"] == "current"} | run.library
    return [i for i in source_ids(final.get("evidence_ids")) if i not in current]


# "tell me" and "remind us" ask for an answer, not for an action.
_ACTION = (
    r"(?:(?:send|write to|tell|notify|inform|remind|let (?!me\b|us\b)[\w ]{2,30} know)\b(?!\s+(?:me|us)\b)|(?:messages?|e-?mail|reminders?|schedule|calendar|diary|diari[sz]e|tasks?|assign|book)\b"
    r"|(?:client|opponent|counsel)(?:['\u2019]s)? (?:update|letter|reply|note|notice)\b"
    r"|(?:update|letter|reply|notice) (?:to|for) (?:the |our )?(?:client|opponent|counsel|other side|court)\b)"
)
_CONSENT = r"(?:approv\w*|authori[sz]\w*|sign(?:ed|s)?[- ]?off|clear(?:ed|ance|s)|permission|consent\w*|go[- ]ahead|agree\w*)"
_CONDITION = r"(?:if|once|when|after|unless|until|till|before|without|provided|subject to|pending|as soon as)"
# "send a message only if approved", "do not book it until I sign off": an action asked for under the condition of consent.
CONDITIONAL_ACTION = re.compile(
    rf"\b{_ACTION}[^.?!;]{{0,120}}\b{_CONDITION}\b[^.?!;]{{0,60}}\b{_CONSENT}"
    rf"|\b{_CONDITION}\b[^.?!;]{{0,60}}\b{_CONSENT}[^.?!;]{{0,80}}\b(?<!not ){_ACTION}",
    re.I,
)
_OPERATIONS = {
    "send_message": r"send|know|messages?|e-?mail|write to|tell|notify|inform|update|letter|reply|notice|note",
    "create_calendar_reminder": r"remind(?:er)?s?|calendar|diary|diari[sz]e|schedule|book|hearing",
    "create_task": r"tasks?|assign|follow[- ]?ups?",
}
# Verbs with which a goal asks for something to be carried out, not only reported.
_DO = re.compile(
    r"\b(?:carry out|carried out|execut\w+|apply|perform|creat\w+|make|set(?: up)?|add|put|place|enter|book|schedule|diari[sz]e|send|issue|assign|open|log|complete)\b",
    re.I,
)


# Other ways of asking for one. Together with _ACTION deliberately wide: only where none of these words stands is a goal taken to ask for no action.
_PERHAPS = re.compile(
    r"\b(?:ping|nudge|chase|alert|warn|contact|call|ring|phone|(?:reply|respond|get back) to|forward|pass (?:it |this )?on|hand (?:it |this )?over|delegate|arrange|"
    r"organi[sz]e|follow[- ]?ups?|set up|put|pop|pencil|block|flag|drop|invite|appointments?|to-?dos?|approv\w*|sign[- ]?off)\b",
    re.I,
)


def asks_for_action(run: _Run) -> bool:
    """Whether a goal, or an approval on file, calls for a reminder, a task or a message. "Remind me who owns this file" does not."""
    return bool(re.search(rf"\b{_ACTION}", run.goal, re.I) or _PERHAPS.search(run.goal) or run.session.workspace.records("approval_note"))


_PART_KINDS = {"reminder": "create_calendar_reminder", "task": "create_task", "message": "send_message"}
_CHANGE = re.compile(
    r"\b(?:fix|correct|updat\w*|chang\w*|refresh|bring|replac\w*|revis\w*|amend\w*|sav[ei]\w*|record|stor[ei]\w*|remember)\b", re.I
)


def _parts_unproven(run: _Run, final: dict) -> list[str]:
    """What the agent's own list of the goal's parts claims, compared with what is really saved."""
    asked = final.get("asked")
    if not isinstance(asked, list):
        return []
    store, actor, problems = run.session.store, run.session.actor, []
    actions = [a for a in store.actions() if store.may_see_action(a, actor)]
    saved = {
        k: [a for a in actions if a["payload"].get("operation") == op and store.receipt(a["action_id"])] for k, op in _PART_KINDS.items()
    }
    waiting = {
        k: [a for a in actions if a["payload"].get("operation") == op and a["status"] == "pending" and not store.receipt(a["action_id"])]
        for k, op in _PART_KINDS.items()
    }
    written = not any(t.name == "write_memory" for t in run.session.available()) or any(
        e["type"] == "record_written" and e["data"]["kind"] in ("memory", "artifact") and e["data"].get("reason") != "seed"
        for e in store.trace()
    )
    for item in asked:
        if not isinstance(item, dict):
            continue
        kind, state, part = str(item.get("kind")), str(item.get("state")).lower(), str(item.get("part"))[:160]
        if kind in ("saved fact", "saved document") and state == "done" and not written and _CHANGE.search(run.goal):
            problems.append(
                f"{part!r} is listed as done, but nothing was saved; use write_memory for the fact, then update_artifact for saved work that shows it"
            )
        if kind not in _PART_KINDS or not asks_for_action(run):  # a small model lists "remind me who ..." as a reminder
            continue
        if state == "done" and not saved[kind]:
            problems.append(
                f"{part!r} is listed as done, but no {kind} was saved; carry it out with prepare_action and apply_action when an approval is recorded, "
                "otherwise save it with prepare_action and list it as waiting for approval"
            )
        elif state.startswith("waiting") and not waiting[kind]:
            problems.append(f"{part!r} is listed as waiting for approval, but no {kind} was saved to approve; save it with prepare_action")
        elif state == "not done" and not waiting[kind] and not saved[kind] and final.get("outcome") in ("success", "abstained"):
            problems.append(
                f"the goal asks for {part!r} and it is not done; carry it out when an approval is recorded, otherwise save it with prepare_action so "
                "that it can be approved, and report needs_approval"
            )
    return problems


# A goal that plainly asks for a value: narrower than _ASKED_FOR, because here a wrong guess costs a call.
_DEMANDED = {
    "responsible": r"\bwho\b[^.?!]{0,40}\b(?:owns?|handles?|leads?|responsible|in charge|takes?)\b|\b(?:name|report|tell me|identify|confirm)\b[^.?!]{0,30}\b(?:owner|responsible (?:person|lawyer))\b",
    "filing_deadline": r"\b(?:filing|submission) (?:deadline|cut-?off)\b|\b(?:deadline|last day) (?:for|to) fil(?:e|ing)\b",
    "format": r"\bwh(?:at|ich) (?:format|style|layout)\b",
    "notice_days": r"\bnotice period\b|\bhow (?:many days|long)\b[^.?!]{0,30}\bnotice\b",
    "fee": r"\b(?:what|which|report|give|tell)\b[^.?!]{0,30}\bfees?\b",
    "confirmed_hearing": r"\bconfirmed (?:hearing )?date\b|\bconfirmed hearing\b",
}


def missing_facts(run: _Run, final: dict) -> list[str]:
    """A value the goal plainly asks for that stands in the answer's sentences at best. The caller reads the facts by name."""
    facts = final.get("facts") if isinstance(final.get("facts"), dict) else {}
    if not run.fact_keys or final.get("outcome") == "abstained":
        return []
    given = {*facts, *(["confirmed_hearing"] if "hearing" in facts else [])}  # `orchestration._same_hearing` completes the pair
    left_out = [k for k, words in _DEMANDED.items() if k in run.fact_keys and k not in given and re.search(words, run.goal, re.I)]
    return (
        [f"the goal asks for {', '.join(left_out)}; give it in facts under that name, or null if no source settles it"] if left_out else []
    )


def outdated_hearing(run: _Run) -> list[str]:
    """A saved hearing date that no current court paper bears out, while one that was read gives another date.

    Worth asking whatever the answer says, but no proof: a paper may speak of another hearing. So nothing is called undone because of it.
    """
    row = next((r for r in run.session.workspace.records("memory") if r["id"] == "hearing"), None)
    if (
        not row
        or not re.fullmatch(r"\d{4}-\d\d-\d\d", str(row["body"]))
        or not any(t.name == "write_memory" for t in run.session.available())
    ):
        return []
    found: dict[str, str] = {}
    for d in run.documents():
        if d["status"] == "current" and authority(d["kind"]) >= 3 and d["doc_id"] in run.read:
            for day, at in dates_in(d["text"], int(str(row["body"])[:4])):
                if re.search(r"\bhear(?:ing|d)\b|\blist(?:ed|ing)\b", d["text"][max(0, at - 120) : at + 80], re.I):
                    found[day] = d["doc_id"]
    if len(found) != 1 or row["body"] in found:
        return []
    [(day, source)] = found.items()
    return [
        f"saved memory 'hearing' holds {row['body']!r}, but the current court paper {source} gives {day}; if it is the same hearing, correct the saved fact "
        "with write_memory and then update the artifacts that depend on it"
    ]


def _left_undone(run: _Run) -> list[str]:
    """Recorded approvals that the goal wants carried out and nobody did.

    An answer such as "the approved task is owned by X" sounds finished. Only a receipt, or a proposal for fresh approval
    when the approved source was replaced, shows that something was done.
    """
    if not _DO.search(run.goal):
        return []
    store, actor, problems = run.session.store, run.session.actor, []
    current = {(d["doc_id"], d["version"]) for d in run.documents() if d["status"] == "current"}
    actions = {a["action_id"]: a for a in store.actions() if store.may_see_action(a, actor)}
    for note in run.session.workspace.records("approval_note"):
        body = note["body"]
        action_id, operation = body.get("action_id"), (body.get("payload") or {}).get("operation")
        words = _OPERATIONS.get(str(operation), "")
        if (
            not action_id
            or store.receipt(action_id)
            or not (re.search(r"\bapprov\w*", run.goal, re.I) or (words and re.search(rf"\b(?:{words})\b", run.goal, re.I)))
        ):
            continue
        fresh = all((s["document_id"], s.get("version")) in current for s in body.get("sources") or [])
        if fresh:
            problems.append(
                f"the approval for action {action_id!r} is recorded and its source is current, but nothing was carried out; call prepare_action "
                f"with exactly its action_id, payload and sources, then apply_action"
            )
        elif action_id not in run.proposed and actions.get(action_id, {}).get("status") != "pending":
            problems.append(
                f"the approved action {action_id!r} rests on a source that was replaced; read the replacement and call prepare_action with the "
                "same action_id, the updated values and the new source, so that it can be approved again"
            )
    return problems


def withheld_action(run: _Run) -> tuple[str, str] | None:
    """The kind of action a goal asks for under the condition of consent, and the words it asks with, unless one of that kind
    is already recorded or proposed."""
    found = CONDITIONAL_ACTION.search(run.goal)
    if not found or run.proposed:
        return None
    operation = next((o for o, words in _OPERATIONS.items() if re.search(rf"\b(?:{words})\b", found.group(), re.I)), "create_task")
    recorded = [r["body"].get("payload", {}) for r in run.session.workspace.records("approval_note")]
    recorded += [a["payload"] for a in run.session.store.actions() if run.session.store.may_see_action(a, run.session.actor)]
    if any(p.get("operation") == operation for p in recorded):
        return None
    sentence = next(
        part
        for part in re.split(r"(?<=[.?!;])\s+", run.goal)
        if CONDITIONAL_ACTION.search(part) or part == run.goal or found.group() in part
    )
    return operation, sentence.strip()


_SAVED = re.compile(r"\b(?:saved?|record(?:ed)?|not(?:ed|e)|stor(?:ed|e)|remember(?:ed)?|kept|keep)\b", re.I)


def _never_saved(run: _Run, final: dict) -> list[str]:
    """What the user stated and the answer or the request calls saved, although no saved fact holds it."""
    if not any(t.name == "write_memory" for t in run.session.available()) or not _SAVED.search(f"{run.goal} {final.get('answer')}"):
        return []
    facts = final.get("facts") if isinstance(final.get("facts"), dict) else {}
    held = [str(r["body"]) for r in run.session.workspace.records("memory")]
    return [
        f"{key}={value!r} was stated by the user but no saved fact holds it; save it with write_memory before saying that it is saved"
        for key, value in facts.items()
        if key in _TEXT_KEYS
        and isinstance(value, str)
        and value
        and _supports(key, value, run.goal)
        and not any(_supports(key, value, body) for body in held)
    ]


_DISPOSAL = {  # what an answer may say a court did, and the words of an order that bear it out
    "sent the case back": (
        r"\b(?:remit\w*|remand\w*(?! (?:prisoner|custody))|sent? (?:it |the \w+ )?back|fresh (?:consideration|decision|disposal|hearing)|de novo)\b",
    )
    * 2,
    "restored an earlier order": (r"\b(?:restor\w+|reinstat\w+|reviv\w+)\b",) * 2,
    "dismissed the appeal": (
        r"\b(?:appeals?|petitions?)\b[^.;]{0,40}\bdismiss\w*|\bdismiss\w*[^.;]{0,30}\b(?:appeals?|petitions?)\b",
        r"\bdismiss\w*|\bno merit|\brejected\b|\bfails?\b",
    ),
    "upheld the decision": (
        r"\b(?:upheld|affirmed|confirmed) (?:the |his |her |their )?(?:conviction|sentence|judgment|order|decision|decree)",
        r"\b(?:uph[eo]ld\w*|affirm\w*|confirm\w*|dismiss\w*|no (?:reason|ground) to interfere|no interference)\b",
    ),
}
_ASKS_ORDER = re.compile(r"\b(?:order\w*|decid\w+|decision|held|hold|rul\w+|dispos\w+|outcome|result|conclu\w+|judgment)\b", re.I)


_WANTS_LAW = re.compile(r"\b(?:authorit(?:y|ies)|case[- ]law|precedents?|judg?ments?|court decisions?|decided cases)\b", re.I)


def no_authority(run: _Run, final: dict) -> list[str]:
    """A goal that asks for authorities is not answered while no judgment was even looked for."""
    tools = {t.name for t in run.session.available()} & {"search_courts", "find_judgment", "read_judgment"}
    if not tools or run.library or not _WANTS_LAW.search(run.goal):
        return []
    return [
        f"the goal asks for authorities, but no judgment was opened; look in the court library ({', '.join(sorted(tools))}) for judgments on the disputed point "
        "of this matter, open the useful ones, and cite them by document_id with what they decide and their limit"
    ]


def misread_orders(run: _Run, final: dict) -> list[str]:
    """An answer about one judgment whose words about the outcome do not fit the court's own final order."""
    named = [i for i in run.library if i in source_ids(final.get("evidence_ids")) or i in str(final.get("answer"))]
    if not named or not _ASKS_ORDER.search(run.goal):
        return []
    # Several judgments: the sentence that names one is compared with that one only.
    about = {i: run.orders.get(i) or final_order(i) for i in named if _asked_about(run, i)}
    if len(about) != 1:
        return []
    document_id, order = next(iter(about.items()))
    said = " ".join(
        s
        for s in re.split(r"(?<=[.;])\s+", str(final.get("answer")))
        if re.search(r"\b(?:supreme court|this court|the court|appeal|finally|ultimately)\b", s, re.I)
        and not re.search(r"\bhigh court (?:had |has )?(?:revers|convict|allow|dismiss|acquit)", s, re.I)
    )
    wrong = [name for name, (claim, proof) in _DISPOSAL.items() if re.search(claim, said, re.I) and not re.search(proof, order, re.I)]
    left_out = re.search(_DISPOSAL["sent the case back"][1], order, re.I) and not re.search(
        _DISPOSAL["sent the case back"][0], str(final.get("answer")), re.I
    )
    if not wrong and not left_out:
        return []
    return [
        f"the answer {'says that the court ' + ' and '.join(wrong) if wrong else 'leaves out that the case was sent back'}, but the final order of {document_id} reads: "
        f"{order[-500:]!r}; state the outcome as this order gives it"
    ]


def _asked_about(run: _Run, document_id: str) -> bool:
    """Whether the goal names this judgment: two words of its title, or its id."""
    title = {w for w in re.findall(r"[a-z]{4,}", judgments()[document_id]["title"].lower())} - {
        "state",
        "union",
        "india",
        "limited",
        "versus",
        "others",
    }
    return document_id in run.goal or len(title & set(re.findall(r"[a-z]{4,}", run.goal.lower()))) >= 2


def names_outside_the_list(run: _Run, final: dict) -> list[str]:
    """Fact names the caller does not know although a listed name shares a word with them and was left empty.

    "filing_date" is such a name beside the listed "filing_deadline". Any other extra fact is harmless and stays unmentioned: "due_date"
    shares only a general word with "proposed_date", and an objection for nothing makes a small model drop facts that were right.
    """
    general = {"date", "days", "name", "number"}
    facts = final.get("facts") if isinstance(final.get("facts"), dict) else {}
    if not run.fact_keys:
        return []
    free = [set(k.split("_")) - general for k in run.fact_keys if facts.get(k) in (None, [], "")]
    given = [v for k, v in facts.items() if k in run.fact_keys]
    return [
        k
        for k, v in facts.items()
        if k not in run.fact_keys
        and v not in (None, [], "")
        and v not in given
        and any(set(str(k).lower().split("_")) & words for words in free)
    ]


def check_work(run: _Run, final: dict) -> list[str]:
    """Compare what the answer implies was done with what is actually stored."""
    session, problems = run.session, []
    outcome = final.get("outcome")
    facts = final.get("facts") if isinstance(final.get("facts"), dict) else {}
    unread = [d["doc_id"] for d in run.documents() if d["doc_id"] not in run.read]
    # A saved fact or receipt is a sufficient basis for an answer, for example after a restart.
    worked = (
        any(o.get("ok") and o.get("tool") for o in run.observations)
        or session.workspace.records("memory")
        or any(session.store.receipt(a["action_id"]) for a in session.store.actions())
    )
    if unread and not run.read and (outcome == "abstained" or (outcome == "success" and not worked)):
        problems.append(
            f"you concluded without reading any document although these are available: {unread[:10]}; read the relevant ones first"
        )
    if outcome == "needs_approval" and not run.proposed:
        problems.append(
            "needs_approval was reported but no proposal was saved; use prepare_action"
            if asks_for_action(run)
            else "needs_approval was reported, but the goal asks for nothing that needs an approval; answer it and report success or abstained"
        )
    if outcome in ("success", "abstained") and withheld_action(run):
        problems.append(
            "the goal asks for an action under the condition of approval and none is recorded; save the action with "
            "prepare_action so that it can be approved, and report needs_approval"
        )
    undone = _left_undone(run)
    problems += undone + ([] if undone else _parts_unproven(run, final)) + _never_saved(run, final)
    readable = {r["id"]: r["body"] for r in session.workspace.records("memory")}
    # Only a value that is proved may replace a saved one.
    backing, _ = check_facts(run, final)
    proved = {k: v for k, v in facts.items() if k in backing or (k not in CHECKED_FACTS and is_stated(run, v))}
    if (
        "confirmed_hearing" in proved
    ):  # a date the court confirmed also replaces the saved one when the answer gives it under this name only
        proved.setdefault("hearing", proved["confirmed_hearing"])
    for key, saved in readable.items():
        value = proved.get(key)
        if isinstance(value, (str, int)) and isinstance(saved, (str, int)) and str(value) != str(saved):
            problems.append(
                f"saved memory {key!r} still holds {saved!r}, not {value!r}; correct it with "
                "write_memory and then update the artifacts that depend on it"
            )
    claimed = {kind: word for word, kind in claimed_effects(str(final.get("answer") or ""), own_only=True)}
    for kind, word in claimed.items():
        if not session.workspace.records(kind):
            problems.append(
                f"the answer says a {word} was saved or sent, but no {kind} entry is saved for this matter; "
                "use check_action, then prepare_action and apply_action if a recorded approval exists, "
                "otherwise report that nothing was saved"
            )
    changed = {
        e["data"]["id"]
        for e in session.store.trace()
        if e["type"] == "record_written" and e["data"]["kind"] == "memory" and e["data"]["version"] > 1
    }
    for row in session.workspace.records("artifact"):
        if isinstance(row["body"], dict):
            stale = [
                k for k in row["depends_on"] or [] if k in changed and k in readable and k in row["body"] and row["body"][k] != readable[k]
            ]
            if stale:
                problems.append(f"artifact {row['id']!r} still shows an old value for {stale}; use update_artifact")
    return problems


def settle_sources(run: _Run, final: dict, backing: dict, evidence: list[str], rejected: list[str]) -> tuple[dict, list[str], list[str]]:
    """A paper that states a reported fact is evidence for it, whatever it says about the claim under check. A paper that
    only holds the disputed number, for something else, is the one that was wrongly relied on."""
    if "citations_checked" not in final and not _CLAIM.search(run.goal):
        return final, evidence, rejected
    proven = {i for sources in backing.values() for found in sources for i in found}
    evidence = list(dict.fromkeys([*evidence, *(i for i in proven if i in rejected or i in refuted_sources(final))]))
    checked = final.get("citations_checked")
    checked = (
        [c for c in checked if not (isinstance(c, dict) and str(c.get("source")).split(":")[0] in proven)]
        if isinstance(checked, list)
        else []
    )
    rejected = [i for i in rejected if i not in proven]
    if _CHECK.search(run.goal) and _CLAIM.search(run.goal):
        disputed = set(periods_in(run.goal))
        for d in run.documents():
            has = set(periods_in(d["text"]))
            if d["status"] == "current" and authority(d["kind"]) >= 2 and has & disputed and d["doc_id"] not in proven and not _is_draft(d):
                evidence = [i for i in evidence if i != d["doc_id"]]
                rejected = list(dict.fromkeys([*rejected, d["doc_id"]]))
    return {**final, "citations_checked": checked}, evidence, rejected
