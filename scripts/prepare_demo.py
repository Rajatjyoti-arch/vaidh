"""Prepare the app for a demo without calling any model. Erases the app workspace only.

    .venv/bin/python scripts/prepare_demo.py

Delivers the first two story updates and puts the supplied hearing reminder forward for approval, exactly as an agent
would propose it. In the app: Approvals, as Nisha, switch on the simulated timeout, approve, execute, execute again.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vaidh import ui  # noqa: E402
from vaidh.runtime import Session  # noqa: E402


def main() -> None:
    runner = ui.open_workspace(reset=True)
    store = runner.store
    for event in ui.updates(runner)[:2]:
        store.set_kv("clock", event["logical_time"])
        for document in event["documents"]:
            runner._add_document(document)
    store.set_kv("ui:cursor", 2)
    request = next(r for r in runner.requests.values() if r.get("approval_record"))
    record = request["approval_record"]
    coordinator = next(i for i, p in runner.people.items() if "coordinator" in p["role"].lower())
    session = Session(store, ui.actor_of(runner, coordinator), None, scope="demo-setup")
    result = session.tool(
        "prepare_action",
        action_id=record["action_id"],
        payload=record["payload"],
        sources=record["source_versions"],
        intent_id=record["intent_id"],
    )
    print("Ready. Waiting for:", result.data["blocked_by"] if result.ok else result.error)
    store.close()


if __name__ == "__main__":
    main()
