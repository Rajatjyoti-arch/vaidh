# Independent reviews and what was done

| Review | Method | Outcome |
|---|---|---|
| `codex-core-review.md` | OpenAI Codex, free review of the core | 4 defects, all fixed |
| `helium-research-evaluation-review.md` | Gemini Helium, research and scoring | 10 findings, all addressed |
| `audit-codex-security.md`, `audit-agy-security.md` | [Cloudflare security-audit skill](https://github.com/cloudflare/security-audit-skill), focused source-only mode | see below |
| `audit-codex-ponytail.md`, `audit-agy-ponytail.md` | [ponytail](https://github.com/DietrichGebert/ponytail) quality audit | see below |
| `audit-codex-web-security.md`, `audit-agy-web-ponytail.md` | The same two methods on the new web app | 3 security and 18 quality findings, each checked against the code. All fixed, with tests for the server side, except two small points: the results page has no second back button (the breadcrumb does this), and saved answers still store their source list |
| `coderabbit-web.md` | CodeRabbit, on the finished web app | 18 points: 13 fixed, 4 refuted by test, 1 no longer applies |
| `audit-fix-verification.md` | Both reviewers check the fixes themselves | 8 gaps confirmed and fixed, one of them caused by a first fix |
| `fresh-readers.md` | three AI readers without any history of the work ([Elephant-Goldfish](https://github.com/google/elephant-goldfish-model)) | 49 remarks before `freeze-9`, each with what became of it |

Every finding was checked against the code first. The privacy, approval, date, scoring and outage defects have tests in
`tests/test_audit.py` that failed before the fix. A few small hardening changes have no test of their own: escaping of quoted
text, exclusive creation of result files, version-aware replanning and the reminder limit.

## The most important one

**Lawyer-private notes reached team-visible briefs.** The structured memory context included a private note in general
requests, and the saved brief was marked `team_internal`. Every measured story run before the fix contains such a brief.
The experiment reported zero disclosures because it checked answers only, not saved records. Now private records enter only
when the request is about them, the result stays private, and a `stored_leaks` metric compares saved text with its sources.

## Accepted, not changed

- **The agent may save facts to memory without a separate approval** (Codex 2). The assignment asks for a memory that
  evolves. Such facts are internal, carry their source and version, and can be revised or deleted. Tasks, reminders and
  messages do need exact approval.
- **A deletion hides the same words from everyone on the matter** (Helium security 10). This is intended: a deleted passage
  should not survive for less privileged readers.
- **A proposal without a due date can match a dated task label.** This rule was written down before the runs.
- **Two copies of the runner started by hand at the same moment** could run the same cell twice. Raw files can no longer
  overwrite each other; the runner is meant to be started once.
- **A reminder can be at most 365 days before a hearing** (Codex, fix check). Kept as a sanity limit.
