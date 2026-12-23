"""VAIDH working interface:  .venv/bin/streamlit run app.py

Model output and document text are untrusted, so they are shown with st.text and never as markdown.
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from vaidh import config, research, ui, workflow  # noqa: E402
from vaidh.llm import LLMError  # noqa: E402
from vaidh.policy import PolicyError  # noqa: E402
from vaidh.runtime import BudgetExceeded  # noqa: E402


def attempt(label, call):
    """Run a slow or fallible step; show the reason for a failure, never a stack trace."""
    try:
        with st.spinner(label):
            return call()
    except (LLMError, BudgetExceeded, PolicyError, ValueError) as error:
        st.error(f"{type(error).__name__}: {error}")
    except Exception as error:
        st.error(f"Unexpected {type(error).__name__}: {error}")
    return None


def flash(actor_id, message=None):
    """A message that survives one rerun and is only ever shown to the person who caused it."""
    key = f"flash:{actor_id}"
    if message is None:
        return st.session_state.pop(key, [])
    st.session_state[key] = st.session_state.get(key, []) + [message]


def sidebar(runner):
    store = runner.store
    with st.sidebar:
        actor_id = st.selectbox("Signed in as", list(runner.people), key="actor",
                                format_func=lambda i: f"{runner.people[i]['name']}: {runner.people[i]['role']}")
        profiles = list(config.PROFILES)
        profile = st.selectbox("Model profile", profiles, index=profiles.index(config.DEFAULT_PROFILE))
        st.write(f"Simulated clock: {store.kv('clock')}")
        strategy = st.selectbox("Workflow strategy for updates", workflow.STRATEGIES,
                                index=workflow.STRATEGIES.index("adaptive"))
        done, total = ui.delivered(store), len(ui.updates(runner))
        st.caption(f"Updates delivered: {done} of {total}")
        if st.button("Deliver next update", disabled=done >= total):
            out = attempt("Delivering and observing...",
                          lambda: ui.deliver_next(runner, strategy, ui.make_llm(profile)))
            if out:
                st.session_state["update"] = out
                st.rerun()
        show_update(runner, ui.actor_of(runner, actor_id))
        st.divider()
        sure = st.checkbox("Yes, erase the app workspace", key="confirm_reset")
        if st.button("Reset workspace", disabled=not sure):
            store.close()
            ui.open_workspace(reset=True).store.close()
            st.session_state.clear()
            st.rerun()
    return actor_id, profile


def show_update(runner, actor):
    out = st.session_state.get("update")
    if not out:
        return
    matter = runner.people[out["observer"]]["matter"]
    readable = [c for c in out["changes"]
                if (d := runner.store.document(c["document_id"], c["version"]))
                and actor.may_access(d["org"], d["matter"], d["visibility"])]
    st.success(f"Last update added {len(readable)} document(s) you can read: "
               + ", ".join(f"{c['document_id']}:{c['version']}" for c in readable))
    if ui.internal(actor, matter):
        for error in out["errors"]:
            st.error(error)
        shown = {f"{c['document_id']}:{c['version']}" for c in readable}
        for entry in (d for d in out["decisions"] if d["change"] in shown):
            st.text(f"{entry['change']}: {entry['decision']} ({entry['reason']})")


def ask_tab(runner, actor_id, profile):
    chosen = None
    for request in ui.suggestions(runner, actor_id):
        if st.button(f"{request['request_id']}: {request['text']}", key=f"suggest_{actor_id}_{request['request_id']}"):
            chosen = request
    with st.form(f"ask_form_{actor_id}", clear_on_submit=True):
        text = st.text_area("Your request", key=f"ask_text_{actor_id}")
        if st.form_submit_button("Ask") and text.strip():
            chosen = text.strip()
    if chosen:
        attempt("Working on the request...", lambda: ui.ask(runner, actor_id, chosen, ui.make_llm(profile)))
    for entry in reversed(ui.history(runner.store, actor_id)):
        with st.container(border=True):
            st.text("Request: " + entry["question"])
            for error in entry["errors"]:
                st.error(error)
            st.text(entry["answer"])
            st.caption(f"Outcome: {entry['outcome']}")
            st.text("Sources: " + (", ".join(entry["sources"]) or "none"))
            used = entry["usage"]
            st.caption(f"{used['model_calls']} model calls, {used['tool_calls']} tool calls, "
                       f"{used['input_tokens']} input and {used['output_tokens']} output tokens, {entry['seconds']} s")


def matter_tab(runner, actor_id):
    store, actor = runner.store, ui.actor_of(runner, actor_id)
    documents = ui.Workspace(store, actor).documents()
    st.subheader("Documents")
    st.dataframe([{"document": d["doc_id"], "version": d["version"], "status": d["status"], "kind": d["kind"],
                   "visibility": d["visibility"], "superseded by": d["superseded_by"] or ""} for d in documents],
                 hide_index=True)
    if documents:
        by_name = {f"{d['doc_id']}:{d['version']} ({d['status']})": d for d in documents}
        name = st.selectbox("Read a document", list(by_name), key=f"doc_{actor_id}")
        with st.container(height=300):
            st.text(by_name[name]["text"])
    for kind, title in ui.RECORD_KINDS.items():
        rows = ui.records(store, actor, kind)
        st.subheader(f"{title} ({len(rows)})")
        for row in rows:
            with st.expander(f"{row['id']} (v{row['version']}, {row['status']}, {row['visibility']})"):
                st.json(row["body"])
                st.caption("Sources")
                st.text(", ".join(f"{s['document_id']}:{s['version']}" for s in row["sources"]) or "none")
                st.caption("History")
                st.json([{"version": h["version"], "status": h["status"], "reason": h["reason"], "at": h["at"],
                          "body": h["body"]} for h in store.history(kind, row["id"])], expanded=False)


def approvals_tab(runner, actor_id):
    store, actor = runner.store, ui.actor_of(runner, actor_id)
    for message in flash(actor_id):
        st.info(message)
    timeout = actor.can_approve and st.toggle(
        "Demo switch: Simulate timeout after saving", key=f"timeout_{actor_id}",
        help="The next execution saves its effect, then the caller gets a timeout.")
    pending, committed = ui.actions(store, actor, "pending"), ui.actions(store, actor, "committed")
    if not pending:
        st.write("No pending actions are visible to you.")
    for action in pending + committed:
        with st.container(border=True):
            st.text(f"{action['action_id']} ({action['status']}, proposed by {action['proposed_by']})")
            st.json(action["payload"])
            for ref in action["sources"]:
                doc = store.document(ref["document_id"], ref["version"])
                st.text(f"Source {ref['document_id']}:{ref['version']}: {doc['status'] if doc else 'unknown'}")
            if action["status"] == "pending":
                decision = store.check_action(action["action_id"], actor)
                st.text("Blocked now: " + "; ".join(decision.reasons) if decision.reasons else "Ready to execute.")
            if not actor.can_approve:
                continue
            shown = ui.digest(action)
            if action["status"] == "pending" and st.button("Approve exactly this payload",
                                                           key=f"approve_{action['action_id']}_{shown}"):
                if attempt("Recording approval...",
                           lambda: ui.approve(store, actor, action["action_id"], shown) or True):
                    st.rerun()
            label = "Execute" if action["status"] == "pending" else "Execute again (safe retry)"
            if actor.can_execute and st.button(label, key=f"execute_{action['action_id']}_{shown}"):
                message = attempt("Executing...", lambda: ui.execute(runner, actor, action["action_id"], timeout))
                if message:
                    flash(actor_id, f"{action['action_id']}: {message}")
                    st.rerun()
    st.subheader("Ledger (effects actually saved)")
    rows = ui.ledger(store, actor)
    st.caption(f"{len(rows)} entries")
    if rows:
        st.dataframe(rows, hide_index=True)


def show_investigation(out):
    st.text(out.get("answer", ""))
    st.text(f"Stop reason: {out.get('stop_reason')}")
    st.subheader("Findings")
    for finding in out.get("findings", []):
        with st.expander(f"{finding['id']} {finding['status'].upper()} ({finding['stance']})", expanded=True):
            st.text(finding["statement"])
            st.text("Check: " + finding["reason"])
            show_evidence(finding["evidence"])
    st.subheader("Competing interpretations")
    for number, item in enumerate(out.get("competing_interpretations", []), 1):
        with st.expander(f"Interpretation {number}"):
            st.text(item["interpretation"])
            st.text("Would be convincing if: " + item["what_would_make_it_convincing"])
            show_evidence(item["strongest_evidence"])
    st.subheader("Missing evidence")
    st.text("\n".join(f"- {m}" for m in out.get("missing_evidence", [])) or "none listed")
    st.subheader("Revisions")
    st.text("\n\n".join(f"Before: {r['before']}\nAfter: {r['after']}\nBecause: {r['because']}"
                        for r in out.get("revisions", [])) or "none")


def show_evidence(spans):
    for span in spans:
        st.caption(f"{ui.case_title(span['document_id'])} | {span['document_id']} {span['source_version']} "
                   f"| characters {span['start']} to {span['end']}")
        st.text(span["text"])


def research_tab(runner, actor_id, profile):
    store, actor = runner.store, ui.actor_of(runner, actor_id)
    suggested = {q["question_id"]: q for q in ui.research_questions(actor)}
    box, chosen = f"question_{actor_id}", f"suggested_{actor_id}"
    for name, item in suggested.items():
        if st.button(f"Use {name}", key=f"use_{actor_id}_{name}"):
            st.session_state[box], st.session_state[chosen] = item["question"], name
    question = st.text_area("Research question", key=box)
    strategy = st.selectbox("Strategy", research.STRATEGIES, key=f"strategy_{actor_id}")
    retrieval_profile = st.selectbox("Retrieval profile", ("plain", "metadata"), key=f"retrieval_{actor_id}")
    if st.button("Investigate", key=f"investigate_{actor_id}") and question.strip():
        attempt("Investigating...", lambda: ui.run_research(
            runner, actor_id, question.strip(), strategy, retrieval_profile, ui.make_llm(profile),
            suggested.get(st.session_state.get(chosen))))
    saved = ui.saved_investigations(runner, actor)
    pick = st.selectbox("Load a saved investigation (no model call)", ["(my latest run)", *saved], key=f"saved_{actor_id}")
    result = saved[pick] if pick in saved else ui.last_research(store, actor_id)
    if not result:
        st.write("Nothing to show yet.")
        return
    for error in result.get("errors", []):
        st.error(error)
    st.text(f"Question: {result['investigation'].get('question')}")
    st.caption(f"Strategy {result['investigation'].get('strategy')}, profile {result['investigation'].get('profile')}; "
               f"usage {result.get('usage')}")
    show_investigation(result["investigation"])


def trace_tab(runner, actor_id):
    store = runner.store
    mine = [s["scope"] for s in reversed(ui.scopes(store, actor_id))]
    if not mine:
        st.write("No requests of yours to trace yet.")
        return
    scope = st.selectbox("Request (newest first)", mine, key=f"trace_{actor_id}_{len(mine)}")
    st.caption(str(store.usage(scope)))
    for row in ui.timeline(store, actor_id, scope):
        st.text(ui.describe(row))
        with st.expander(f"raw JSON, event {row['seq']}"):
            st.json(row["data"])


def results_tab():
    summary, rows = ui.results()
    if summary:
        st.markdown(summary)
    else:
        st.write("Measured runs are not finished: there is no results/SUMMARY.md yet.")
    if rows:
        st.dataframe(rows, hide_index=True)
    else:
        st.write("No results.csv yet.")


def main():
    st.set_page_config(page_title="VAIDH", layout="wide")
    runner = attempt("Opening the workspace...", ui.open_workspace)
    if runner is None:
        return
    try:
        actor_id, profile = sidebar(runner)
        st.title("VAIDH legal-matter assistant")
        ask, matter, approvals, investigate, trace, results = st.tabs(
            ["Ask", "Matter", "Approvals", "Research", "Trace", "Results"])
        with ask:
            ask_tab(runner, actor_id, profile)
        with matter:
            matter_tab(runner, actor_id)
        with approvals:
            approvals_tab(runner, actor_id)
        with investigate:
            research_tab(runner, actor_id, profile)
        with trace:
            trace_tab(runner, actor_id)
        with results:
            results_tab()
    finally:
        runner.store.close()


main()
