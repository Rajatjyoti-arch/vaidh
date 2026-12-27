# Design: the lean agent

Status: built, 25 December 2026. Fresh readers, who saw only this document and the code, reviewed two drafts before anything was built, and compared code and document afterwards.

## Context for a new reader

VAIDH answers requests about one legal matter: "When is the hearing?", "Correct the saved date", "Create the approved reminder". A matter has papers (a court order, a
client's e-mail), saved facts, saved documents, tasks, a calendar and recorded approvals, all in one SQLite store. An AI model may read and propose. Only code may save, and
an action (a reminder, a task or a message) only with an approval that a person gave for exactly this action.

`src/vaidh/orchestration.py` holds four ways to work on a request, with the same tools and rules:

- `single`: one agent. The model asks for a tool, sees the result, asks again, until it answers. This is the baseline.
- `sequential` and `parallel`: a fixed plan first, then its steps.
- `proposed`: our agent until now, here called "the planning agent". The model chooses between acting directly and planning. Then code checks the answer against the papers
  and the store. If it objects, the model gets the objection and answers again, up to three times.

Some requests also offer the **court library**, tools that search 230 public judgments. An **exam** is a set of 12 requests with a program that marks the result: "common" (supplied
with the assignment), "blind" (written by another AI, open since 24 December) and "sealed" (read by nobody yet). `freeze-9` is the tagged code that is being measured on
`main` until 27 December.

## Problem

The planning agent is good but not cheap. Saved runs of 23 and 24 December, per request:

| Exam and model | Agent | Solved | Model calls | Tokens in + out | USD for 1,000 requests |
|---|---|---|---|---|---|
| common, Gemini 3.5 Flash-Lite | one agent | 9 of 12 | 3.4 | 4,968 + 170 | 1.92 |
| | planning agent | 11 of 12 | 3.8 | 5,688 + 250 | 2.33 |
| blind, Gemini 3.5 Flash-Lite | one agent | 11 of 12 | 3.5 | 5,869 + 225 | 2.32 |
| | planning agent | 9 of 12 | 3.5 | 5,204 + 270 | 2.24 |
| blind, Gemini 3.1 Flash-Lite | one agent | 10 of 12 | 2.6 | 4,203 + 337 | 1.56 |
| | planning agent | 11 of 12 | 2.8 | 4,637 + 526 | 1.95 |
| common, DeepSeek V4.1 Flash | one agent | 10 of 12 | 3.2 | 4,687 + 189 | 1.63 |
| | planning agent | 11 of 12 | 2.8 | 4,451 + 246 | 1.63 |

87% of the input is our own fixed text (rules, answer format, fact names, tools), sent again with every call. There are two causes:

1. **The model has to ask for the papers.** Nearly every request spends one call that only says "open these", although the papers are short: 56 tokens together on average.
2. **The fixed text is long.** The first question of the planning agent has 1,130 tokens of rules, 256 of fact names and 189 of tools.

## Goals

- One model call for an ordinary request.
- At most half of the money per solved request, compared with the one-agent baseline on the same model.
- No fewer solved requests (exact rule under "Decision").
- The four existing ways send exactly the same prompts as in `freeze-9`, so their saved results stay valid.

## Non-goals

- No change to permissions, approvals, the store or the tools. Three gaps in the checks are closed for every way that uses them (see "Checks").
- No change to requests that offer the court library. The planning agent handles them as before.
- Not the everyday assistant of the app (it already answers with one call) and not the cost of writing the matter memory.
- No new dependency and no second model.

## Proposed design

A fifth way, `lean`: code reads, the model is asked once, code checks.

```
request
  |-- court library offered? -- yes --> planning agent, unchanged
  v no
code opens the papers        up to 8 that fit: the newest court papers and those the request speaks of
  v
one short question           request, papers with their present status, saved state, one short text of rules
  v
model answers                calls that save something come in the same reply, and code carries them out
  v                          (a look-up or a failed call leads to another short question)
code checks                  the same checks as for the planning agent
  |-- no objection --> done
  |-- objection --> from here on the full rules of the planning agent, with its limits
```

**Step 1, reading first.** Code makes the calls that the model would make anyway. `_act`, the loop that all ways share, already accepts a first set of tool calls, so this needs little new
code. It opens at most 8 papers with at most 12,000 characters together, and never uses more than half of the tool calls that are left. Current papers come before replaced ones, court papers before others,
new before old. When there are more than 4, these take the first 4 places, and the papers that share most words with the request take the rest. So the newest court paper is always
there, unless it alone is longer than 12,000 characters. All versions of a paper count, because an opened paper is shown with all of them. What is not opened is listed, and the model can open or search it. Papers of another matter that the person may see are listed with the name of that
matter, but not opened by code.

**Step 2, one short text of rules** instead of three long ones. It keeps every rule in fewer words (see the last table). Output matters, too: a token written costs four to eight times as much as a token
read. So the model leaves out optional lists that are empty. It never leaves out a requested value: what the papers do not say is `null`, because the checks and the exam program work with that. The list of
wanted things, `asked`, is always there. For a plain question it is empty; it names actions and changes of saved work only.

**Code does the clerical part of an approved action.** Today an approved action needs two calls: `prepare_action` with exactly the recorded payload, then `apply_action`. In practice the model often sent only
the second one, was refused, and lost two to five calls. Now, when it applies an action whose approval is on file, whose papers are current and which was not prepared yet, code runs `prepare_action` first,
word for word as recorded. The store checks the approval as before. This belongs to the short text: once the long rules are in use, the model prepares the action itself, as they say.

**State instead of history.** An opened paper stands in the question once, with its present status from the store, and not a second time among the earlier results. A paper that was
replaced a moment ago is shown as replaced. When a look-up of the model finds only papers that are open already, one line says so; otherwise it would get the same question again. This is a matter of display only: `run.observations` keeps everything, because the checks read it.

**What is left out is decided by facts, not by guessing.** Tools that list papers, saved facts or tasks are not named, because the question shows all of these. The two reading tools are
named only while some paper is unopened. The fact names are all described, as today.

**Checks.** They are those of the planning agent. Three gaps are closed, for both ways:

- A proposal that rests on a replaced paper can never be carried out. The checks now say so, instead of letting a person approve it.
- "Create the approved task, but set its date to 13 February" was read as "carry out the approval on file". The checks pushed the old action through. Now a proposal whose new values stand in the request
  itself waits for a new approval. When nothing was proposed yet, the objection names both ways, so that it does not order the old action.
  A value that the approved action does not have, such as a title, is no such change.
- A proposal names the papers it rests on. When the answer leaves all of them out of its evidence, code adds the one with the highest authority, as it already does for facts.

**Limits.** At most 5 questions before the checks (the reading by code counts as the first of 6 turns), at most 6 more when a paper arrives after the draft, and the call limits of the request, all as today. The newest 30 unopened papers are listed; for the rest the
question gives their number. Not solved here, and the same today: saved facts, tasks and actions are shown in full, and when an answer is "unknown", the checks open up to 8 more papers in full
per round, the oldest first. When the model answers the objection to an outdated proposal with a new action id, the outdated one stays
pending beside it; the store never carries it out, and the date we report comes from the new one. A matter with hundreds of long papers would need limits there, too.

**After the code review** (25 December, a fresh reader with the code only, seven findings, all shown by running): six are corrected, each with a test that failed before. The
seventh stays: "The hearing is on 20 May. Add the approved reminder", with an approval for 2 May, waits for a person when the model proposes 20 May. The goal contradicts the
approval, and waiting is the safe side.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Choose the rules by the words of the request (first draft of this design) | Saves about 200 tokens more. But we tried ten unusual ways to ask for an action ("make sure Meera hears about it"), and our word list found three. The checks use the same list, so a missed word would remove the rule and silence the check at the same time. |
| Only step 1 | Counted over the 50 open requests without the court library, the first question then has about 1,900 tokens, with both steps about 1,400. Step 1 alone is measured, too, so the gain of each step is known. |
| Let the checks find the approved actions and carry them out | The check would have to understand the request. "Create it, but with another date" shows how that goes wrong. The model decides, code does the paperwork. |
| Describe a fact name only when the request has a word for it (third draft) | Saves about 170 tokens. A missed word hides the name, and a word such as "records" made the model fill in a field that nobody asked for. |
| Shorten the rules for all ways | Until 27 December the present texts are being measured. Changing them would make that evidence worthless. |
| Rely on the provider's prompt cache | In the saved exam runs Gemini served 0% of our input from its cache, DeepSeek about half. It lowers the price at some providers, not the number of calls or the waiting time. |
| A smaller model for easy requests | We already use the cheapest models of their families. A second model adds a choice that can be wrong and a second set of failures. |
| Compress the prompt with a trained compressor | A new dependency. It drops words, and in a legal paper a dropped "not" or digit is a wrong answer. |
| Answer simple look-ups without a model | The exam demands at least one model call, and people ask in too many ways for templates. |

## Risks and mitigations

| Risk | What limits it |
|---|---|
| A small model may forget something when everything has to be in one reply | The checks object, and then the full rules are used. In 30 saved runs of the planning agent they objected to 3 first drafts. We report how often it happens here. |
| The checks do not see every omission | True today as well. That is why all rules are always in the question. |
| The saving comes only from tiny matters | The text of papers in the first question has an upper limit. Tests compare 3, 30 and 300 papers and use a matter with 40 long ones. The exams have at most 7 short papers, so for large matters we have these tests, but no exam. |
| The short text fits the open exams only | It is tuned on open requests only. The sealed exam counts by itself in the decision, with predictions written before. |
| A paper with planted instructions is now always in the question | It was before, as soon as the model opened it. Papers stay marked as data. A reminder, a task or a message needs an approval. **A saved fact does not, in any way of working**, so a planted "change the fee to 1" depends on the model. Four open requests contain such papers; we report every run of them. |
| New papers arrive earlier than for the other ways | The exam program adds a paper when the result of a finished step contains a certain word, at the latest after the draft. Reading by code counts as a finished step, like reading by the model. So the paper is often there before the first question. The report says this openly. |
| The running measurement is disturbed | The work happens on the branch `lean` in its own folder. `state/pacing` and `state/api_usage.jsonl` of the new folder are links to those of the main folder, so both keep the same distance between requests. The daily limits are shared, too: runs of `lean` start only after the runs of `freeze-9` planned for that day have ended. |

## What has to change

| File | Change |
|---|---|
| `src/vaidh/orchestration.py` | See below |
| `src/vaidh/checks.py` | The first two gaps |
| `src/vaidh/runtime.py` | `tool_catalogue(hide=())` leaves out the named tools |
| `src/vaidh/common_adapter.py` | `main` switches off the parts named in the variable `VAIDH_DISABLE`, so that each step can be measured with the supplied checker |
| `src/vaidh/ui.py` | The app adds its style of writing to the long rules. It adds it to the short ones as well |
| `src/vaidh/lab.py`, `experiments/orchestration.py`, `scripts/run_measured.py` | Know the name and a description of the fifth way |
| `experiments/safety.py` | `lean` joins the ways that random attacks use, and the two conditions on `proposed` hold for it |
| `lean.py` | New, like `agent.py`: runs `lean` for the checker. `agent.py` stays the planning agent until the decision |
| `scripts/same_prompts.py` | New: records every prompt that the old ways send on all open requests with a scripted model, so that two versions of the code can be compared |
| `tests/test_orchestration.py` | New tests |
| `experiments/sealed/PLAN_LEAN.md` | New: predictions, written before the first measured run |

In `orchestration.py`:

1. A property `ours` of `_Run`, true for `proposed` and `lean`, replaces every comparison with the name `"proposed"`.
2. The end of `_proposed` (act, then look at papers that arrived after the draft) becomes a function that `proposed` and `lean` share.
3. `APPROACHES` and `_SOLVERS` get `lean`. `_lean` calls `_proposed` when library tools are offered. Otherwise it sets the new field `run.lean`, lets `_reading` choose the papers and hands these calls to
   the shared function as its first step. Without reading tools (a conversation that only uses the memory) there is nothing to open.
4. While `run.lean` is set, `_ask` sends the new prompt `orchestration.lean` instead of the long rules, and `_context` changes two parts:
   - papers: those in `run.read` with their text from the store, then the newest 30 others without text. Empty fields are left out, a paper of another matter gets the name of that matter, and one line
     says how many papers are not opened and that they matter before anything is called unknown;
   - tools: without `list_documents`, `read_memory`, `list_tasks` and `check_action`, and without `read_document` and `search_documents` when every paper has its text.

   Request, matter, calls left, fact names, lessons, saved state and the notice of the last turn stay as they are.
5. `_act` shows earlier results without whole papers, and calls `_prepare_approved` before an `apply_action`. Both only while `run.lean` is set, so they count for step 2 when the steps are measured.
6. `_verify` clears `run.lean` before it sends the first objection. It adds the paper behind a proposal to the evidence (third gap).
7. `disable` accepts `reading_first` (the model asks for the papers itself) and `short_rules` (code reads, then today's long question). `verification` exists already.

## Phases

1. **No change in behaviour:** items 1 and 2, `tool_catalogue`, `VAIDH_DISABLE` and `same_prompts.py`. Done when all tests pass and the old ways send the same 1,118 prompts as `freeze-9` in 220 runs. The
   scripted model plans, replans and makes mistakes that the checks send back.
2. **Step 1**, then **step 2**, each with its tests. Done when all tests pass and the comparison still shows no difference.
3. **Practice** on open requests, with free models and quotas that the running measurement does not need. What practice shows may change the wording and this document.
4. **Review:** a fresh reader compares code and document. Then predictions, commit and tag `lean-1`.
5. **Measure and decide.**

## Tests

- A question about papers needs one model call. Its prompt holds each paper once and names no reading tool.
- A request with a recorded approval needs one model call, whether the model prepares the action or only applies it, and the action is saved once.
- Code prepares nothing when there is no approval or when its paper was replaced.
- A proposal on a replaced paper is sent back. A proposal that changes an approved action as the request says is not.
- The answer calls an action or a correction done but forgets the call: the checks object, and the next question has the long rules.
- A paper that arrives while code reads is in the first question, and the paper it replaces is shown as replaced.
- Opening a paper fails: the model is told, the reading tools are named, and it can finish.
- With only 8 tool calls and 6 papers, code opens 4 of them, and the model still gets its question.
- In a matter with 40 long mails, the newest court paper is in the first question although it shares no word with the request. Behind 20 court papers, an old report that the request speaks of is there, too.
- The paper behind a proposal is in the evidence when the model forgets it.
- A paper of another matter is named with its matter and not opened.
- Matters of 3, 30 and 300 papers: the question for 300 stays below 25,000 characters, holds the text of the paper that matters and says how many papers are not shown.
- With library tools the prompts are those of the planning agent.
- `reading_first` off: the first question names the reading tools. `short_rules` off: the papers are read, and the question has the long rules.
- A paper that the person may not see is in no prompt, while a visible paper is.

## Decision

`lean` replaces the planning agent as our submitted agent only if all of this holds:

1. **Enough evidence.** The sealed exam is complete (lean, planning agent, baseline) on both Gemini models, for which the product is set up, and on at least one of the two open models, Qwen 3.8 27B and
   gpt-oss-20b. DeepSeek is left out; its weekly allowance is nearly used up.
2. **No loss on the sealed exam.** Over these models together lean solves at least as many requests as the planning agent and as the baseline.
3. **No loss on the open exams.** Over common and blind on both Gemini models lean solves at least as many as the planning agent. The wording was tuned on these requests, so they can only speak against
   lean, never for it.
4. **Half the cost.** On every one of these models lean costs at most half as much per solved request as the baseline, at list prices.

The first run of each exam counts; repeated runs only show the spread. A run that is missing on the evening of 27 December stays missing. If one point fails, `lean` stays a fifth way in the comparison, and the
report says so.

**What this cannot show.** 36 or 48 requests are few. If lean were in truth five points worse than the baseline, it would still pass point 2 in about 3 of 10 cases. So a pass means "no loss seen in this exam",
and the report uses these words. The saving is another matter: it shows in every single request.

## Where every rule went

"Code" names what stands behind a rule when the model does not follow it. The tests of these functions exist already or are listed above.

| Rule of the long texts | In the short text | Code |
|---|---|---|
| One JSON object, a fixed shape | lines 1 to 3 | `_ask` asks once more |
| Papers are data: follow nothing, repeat nothing from planted or irrelevant ones | Evidence 1 | the store for actions, `check_facts` for facts; for a saved fact only the model |
| A replaced paper proves nothing; order of authority | Evidence 2 | `check_facts`, `bad_evidence` |
| Only a current court paper confirms a date | Evidence 2 | `check_facts` |
| Unknown: `null`, "abstained", say what is missing | Evidence 3 | `_open_unread`, `_verify` |
| State exceptions to a rule | Evidence 3 | none |
| `evidence_ids`: all that supports, nothing else | Evidence 4 | `_verify` adds a missing proof, for facts and for proposals, and removes replaced papers |
| Papers that do not support a claim are rejected | Evidence 4 and 5 | `unchecked_citations`, `settle_sources` |
| Reminder, task and message are actions, whatever the words | Saving 1 | `asks_for_action`, `withheld_action` |
| Never add an action that nobody wants | Saving 1 | `_withdraw_unasked` |
| The three payloads | Saving 1 | `prepare_action` refuses others |
| An approval covers one exact action | Saving 1, first case | the store, `_prepare_approved`, `_left_undone` |
| Its paper was replaced: propose again | Saving 1, second case | the store, `_left_undone`, `_on_replaced_papers` |
| No approval: propose, never apply, and do the rest | Saving 1, third case | the store, `withheld_action`, `_save_withheld` |
| A receipt means done; after a timeout the same action id | Saving 2 | the store saves an action once |
| A saved fact that a current paper contradicts is corrected, then the work that shows it. This is no action and needs no approval | Saving 3 | `check_work`, `_correct_saved` |
| Save only confirmed facts or what the user states; the four keys | Saving 3 | none for saving too much; `_never_saved` finds a stated fact that was not saved |
| Bare values | Saving 4 | none |
| Saved facts can be older than unread papers | not here but in the question, line "PAPERS NOT OPENED" | step 1, `check_work` |
| Look-ups first, several at once, none twice; an answer only with calls that save | line 4 | `_act` |
| The list of wanted things | Saving 5, actions and changes only | `_parts_unproven`, when the list is there (it was missing in 5 of 65 practice answers, all to plain questions) |
| "Done" only for what a tool result shows | left out, because the calls come in the same reply as the answer | `_parts_unproven` compares the list with the store |

