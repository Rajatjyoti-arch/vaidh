# Words used in this project

| Word | Meaning |
|---|---|
| Matter | One legal case of the law firm, with its own papers, people, facts and tasks |
| Everyday assistant | What answers in the app by default: one model call over the papers of the matter, then the checks in code (`workflow.py`) |
| One agent, ours, fixed plans | The approaches of Task 1: `single`, `proposed`, `sequential` and `parallel`. The README says what each does |
| Story | A matter whose papers arrive one after the other, with questions in between |
| Common cases, blind exam | The 12 requests supplied with the assignment (C01 to C12), and 12 that nobody had seen (B01 to B12) |
| Handbook | The working rules in the agent's instruction |
| Cell | One case, one approach, one model, one run |
| Day | In an attack: one simulated stretch of work with a hostile or a damaged model |
| Paper, source | A document in a matter. It has a version, and a new version replaces the old one |
| Visibility | Who may read a paper: shared with the client, the team only, or the lawyers of the matter only |
| Authority | How much a paper may decide. A court's notice settles a hearing date, a chat message does not |
| Fact, saved facts | One statement kept in memory with the exact words that prove it and who said it. All of them together are the "structured memory" |
| Proposal | An action the model suggests: a reminder, a task or a message. Nothing has happened yet |
| Approval | A person's yes to exactly this action, with this text, this date and these sources |
| Receipt | The proof that an action was carried out. It is written together with the action, or not at all |
| Stale | Resting on a paper that was replaced, so it must be looked at again |
| Tombstone | What remains of a deleted fact: enough to stop it from coming back, never shown |
| Lesson | General advice the agent keeps from one of its own failed jobs. No names, dates or case text |
| Check | An objection that code raises against a draft, before anybody sees it |
| Repair | The model gets the objections and may mend its draft, at most three times |
| Reactive, proactive, adaptive | Waits for a question; reviews every change; reads what is new and reviews it only when something in it matters for saved work |
| Trace | The record of every step of a run |
| Phase | Which measurement a run belongs to: `dev`, `final`, `post_fix`, `round2`, `round3`. Phases are never mixed |
| Freeze | A tag after which the code of a measurement does not change |
| Blind, sealed | Requests and their right answers written by another AI model (OpenAI Codex), not by a lawyer. Nobody opens them before all runs on them have ended |
