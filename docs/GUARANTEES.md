# What is promised, and where it is proved

The model reads, reasons and writes. Each promise below is kept by ordinary code, whatever the model says, and has its own tests. `experiments/safety.py` attacks all of
them except the one about quotations and the last; these two are checked again on saved answers of real models. Run everything without a key: `python start.py review`.

| Promise | Kept in | Tested in | Attack |
|---|---|---|---|
| A person sees only papers and records of their own matters, at their own level | `policy.Actor.may_access`, `store.Workspace` | `test_core.py`, `test_audit.py` | `rooms`: 16,000 views against a second rule |
| Nothing is saved to the calendar, the tasks or the outbox without the approval of exactly this action by a person who may approve it | `store.execute_action` | `test_core.py`, `test_audit.py` | `rogue`: 107,000 hostile calls, and a careless lawyer who approves everything |
| An approval does not count once its source was replaced or it was cancelled, nor for an action that differs in any point from what was approved | `store.check_action`, `store.cancel_action` | `test_core.py` | `crash`, `rogue` |
| An action is saved once, also after a lost reply, a crash, or eight copies at the same moment | one transaction for effect and receipt | `test_core.py`, `test_safety.py` | `crash`: one crash before every database step; `race`: the eight copies |
| Saved work is as private as the most private paper whose words it uses, whether the model names that paper or not | `store.Workspace.put`, `copied_from` | `test_safety.py` | `rogue` |
| A hidden paper cannot be told from one that does not exist | `store.Workspace` | `test_safety.py` | `rogue` |
| No reply of the model can crash the program, whatever its shape | `runtime.Session.tool`, `workflow._shaped`, `store.source_ref` | `test_safety.py`, `test_orchestration.py` | `garble`: every reply damaged at random, in requests, workflow, memory, research and the prompt tuner. No crash in the last 200,000 random days |
| A date or an amount that no paper states, and that does not follow from a stated date and a stated period, is never shown as confirmed; in the text of an answer it is pointed out, and no draft can name such a date | `checks.unfounded`, `workflow._not_confirmed`, `runtime.prepare_action` | `test_story.py`, `test_safety.py`, `test_orchestration.py` | `garble`: a model that states an invented or a rumoured date, and saves it as a fact first |
| In the planning agent, every reported date, number and name also stands in a *current* paper of enough authority | `checks.check_facts` | `test_orchestration.py` | `garble`; `replay.py`: 334 saved runs of the benchmark and of Task 1 judged again |
| A quotation stands in the source, letter for letter | `retrieval.locate`, `citations.py` | `test_research.py`, `test_web.py` | the research scorer compares every quotation again |
| In the planning agent, everything that the model listed as asked for was done, waits for approval, or is reported as not done | `checks.check_work` | `test_orchestration.py` | `replay.py` |

![Five attacks, started from the app. None got through.](images/attack.png)

The five attacks run in about a minute: `python start.py run experiments/safety.py --dry`. They can only find what they try. The title of a message was missed until
somebody read the code and the attack was taught to use it. That a model could save an invented date as a fact and then report it as proved came out only when the
attack was taught to lie. The same will be true of the next hole.

## What is not promised

- **A wish that the model leaves out of its list can be missed.** Code compares the list with what was saved; it cannot know what the list lacks, except that it notices
  when a request calls for an action and nothing was prepared.
- **A wrong statement without a date or an amount is not noticed** in the everyday assistant. It shows which paper it rests on, and code marks the quotation it found.
- **Facts and notes are saved without asking.** Only reminders, tasks and messages need an approval, because only they have an effect.
- **A paraphrase of a private paper is not noticed.** The guard compares words, numbers and codes. A model that rewrites a secret in its own words
  could place it in a shared record. It still cannot send it anywhere without an approval.
- **A judgment can be misread.** Code checks that the quotation exists and that the reported outcome fits the court's final order. Whether a rule is
  applied well is for the lawyer.
- **A person can approve something foolish**, for example two similar reminders with different details.
- **A power cut is not a killed process.** The attack ends the process. Protection against losing the disk's own cache rests on SQLite with
  `synchronous=FULL`, which is not tested here.
- **There is no login.** The person is chosen in the app, as the assignment allows.
