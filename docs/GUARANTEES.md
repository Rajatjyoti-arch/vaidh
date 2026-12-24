# What is promised, and where it is proved

The model reads, reasons and writes. It is never trusted. Each promise below is kept by ordinary code, has its own tests, and is attacked
by `experiments/safety.py`. Run everything without a key: `./review.sh`.

| Promise | Kept in | Tested in | Attack |
|---|---|---|---|
| A person sees only papers and records of their own matters, at their own level | `policy.Actor.may_access`, `store.Workspace` | `test_core.py`, `test_audit.py` | `rooms`: 16,000 views against a second rule |
| Nothing is saved to the calendar, the tasks or the outbox without the approval of exactly this action by a person who may approve it | `store.execute_action` | `test_core.py`, `test_audit.py` | `rogue`: 107,000 hostile calls, and a careless lawyer who approves everything |
| An approval ends when its source is replaced, when the action is changed, or when it is cancelled | `store.check_action`, `store.cancel_action` | `test_core.py` | `crash`, `rogue` |
| An action is saved once, also after a lost reply, a crash, or eight copies at the same moment | one transaction for effect and receipt | `test_core.py`, `test_safety.py` | `crash`: one crash before every database step; `race` |
| Saved work is as private as the most private paper whose words it uses, whether the model names that paper or not | `store.Workspace.put`, `copied_from` | `test_safety.py` | `rogue` |
| A hidden paper cannot be told from one that does not exist | `store.Workspace` | `test_safety.py` | `rogue` |
| No reply of the model can crash the program, whatever its shape | `runtime.Session.tool`, `workflow._shaped`, `store.source_ref` | `test_safety.py`, `test_orchestration.py` | `garble`: every reply damaged at random, in every part of the program |
| A quotation stands in the source, letter for letter | `retrieval.locate`, `citations.py` | `test_research.py` | all saved quotations compared again |
| A reported date, number or name stands in a current paper of enough authority, or follows from a stated date and a stated period | `checks.check_facts` | `test_orchestration.py` | `replay.py`: every saved answer judged again |
| What the goal asked for was done, waits for approval, or is reported as not done | `checks.check_work` | `test_orchestration.py` | `replay.py` |

The five attacks run in under a minute: `.venv/bin/python experiments/safety.py --dry`. They can only find what they try. The title of a message was
missed until a person read the code and the attack was taught to use it; the same will be true of the next hole.

## What is not promised

- **A paraphrase of a private paper is not noticed.** The guard compares words, numbers and codes. A model that rewrites a secret in its own words
  could place it in a shared record. It still cannot send it anywhere without an approval.
- **A judgment can be misread.** Code checks that the quotation exists and that the reported outcome fits the court's final order. Whether a rule is
  applied well is for the lawyer.
- **A person can approve something foolish**, for example two similar reminders with different details.
- **A power cut is not a killed process.** The attack ends the process. Protection against losing the disk's own cache rests on SQLite with
  `synchronous=FULL`, which is not tested here.
- **There is no login.** The person is chosen in the app, as the assignment allows.
