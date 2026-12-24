# Three readers who knew nothing of the work

On the evening of 24 December 2026, before `freeze-9`, three AI reviewers got one task each and none of the history. The method is Google's
[Elephant-Goldfish model](https://github.com/google/elephant-goldfish-model): whoever wrote something cannot see its gaps. They could read, but not change anything,
and none of them opened a sealed file.

They made 49 remarks. Each was checked against the code before anything was changed. "Code" means that the program changed, "text" that a document said more, less
or something else than the truth.

## 1. Do the documents say what the code does? (20)

| # | Remark | What became of it |
|---|---|---|
| 1 | "A reported date stands in a current paper" holds for the planning agent only; the everyday assistant called a wrong date "confirmed" | **code**: every date and amount is looked up in both assistants, and only a paper that states a date can confirm it. Following this up led to two more holes, see below |
| 2 | Deleting a fact does not remove its words from the papers that the assistant reads | text |
| 3 | "Nothing is saved without approval" is wrong for facts and notes | text |
| 4 | The tag `freeze-9` does not exist yet | set |
| 5 | The first repeats on G35 ran on older code; their workflow result (5 and 7 of 11) was missing in the README | text, with the numbers |
| 6 | The exams have no line in `progress.jsonl` | text |
| 7 | The total cost was out of date | text |
| 8 | An approval comes back to life when a changed action is changed back | text: it counts for exactly the action that was approved, and for no other |
| 9 | Not every promise is attacked, and one test file was named wrongly | text |
| 10 | 67 of 427 raw files hold no trace | text |
| 11 | Two result folders did not exist yet, one command was missing, saved attacks were old | text; attacks saved again |
| 12 | The command for the story failed as written | text |
| 13 | "The rules held in every run": in the first measurement one repeat of C10 lost a reminder, for both agents | text: nothing without approval and nothing twice |
| 14, 15, 19 | Three lines of the decision log pointed to the wrong place or promised a measurement that was not planned | text; the measurement was added to the plan |
| 16 | The number of the knock-out tool was old | run again: 530 of 546 |
| 17, 18, 20 | Wrong or too strong words in the glossary, the design notes and the README | text |

## 2. Does a stranger understand it? (15)

| # | Remark | What became of it |
|---|---|---|
| 1 | Nobody explains what "ours" is, and the other side has four names | text: defined before the first table |
| 2 | The promises leave out their most important exception: the check of the work relies on the model's own list | text, under "What is not promised" |
| 3 | By the plan's own rule, "better" was impossible from the start | plan: says so, and what follows from each result |
| 4, 7 | It is unclear which version and which agent a number belongs to | text: a new main table |
| 5 | It is not said which way of reading was kept, and whether R01 and R02 were counted before the choice | text: they were, once. That choice was not blind |
| 6, 9, 13 | "3 of 12", "1 of 13" and four different totals are read wrongly without their conditions | text |
| 8 | Three opening sentences are bigger than the files behind them | text |
| 10 | One of the "new" models had been used for practice | plan |
| 11 | Only a fixed plan could prove us wrong about planning, not the single agent | plan: one agent can |
| 12 | The rows of the decision log do not follow its own first sentence | text, and a column that says which version first had an idea |
| 14 | "One minute" needs a set-up that is explained a hundred lines later | text and script: it installs itself, and takes about two minutes with the data pack |
| 15 | Eight words were used and never explained | glossary |

## 3. Does the last measurement measure what its plan says? (14)

| # | Remark | What became of it |
|---|---|---|
| 1 | In the memory experiment a refused call turned into "0 right", and nothing showed it | **code**: such a run is marked, and the case goes on where it stopped |
| 2 | A failed call of the prompt editor turned into "no edit proposed", and the editor had never been asked a real question | **code**. The first real question showed that *every* proposal was refused: a practice paper names a day in May, and the instruction says what an approval "may" cover |
| 3 | A lost run was marked as done and never repeated | **code** |
| 4 | An exam on a model with 100 requests a day might never end | **code**: two halves, and each agent goes first once |
| 5 | Refused attempts use up the calls of a case | the assignment wants them counted, so they still are; **code**: a run spoiled that way is repeated, and requests keep more distance |
| 6 | "Interrupted" was decided from the wrong events, in both directions | **code**: one rule, `vaidh.results.spoiled` |
| 7, 8, 9, 11, 13 | Rules without a consequence, a unit, a field or a smallest difference | plan |
| 9 | The number of calls counted every attempt, so an overloaded server could decide a comparison | **code**: replies are counted as well |
| 10 | Exams that were put aside appeared as results | **code** |
| 12 | The saved name of the model was the one we asked for, not the one that answered | **code** |
| 14 | Nothing checked that the measured code is the frozen one | the start script compares the code with the tag and the sealed files with their hashes |

## What the first remark led to

The check of dates was tried on 209 saved answers of real models. It found one invented date, "13 June", that nobody had noticed, and objected to none of the other 931
statements. Then the attacking model was taught to state an invented and a rumoured date.

- An order could lend its rank to a date that only an e-mail named. Now the paper that confirms a date has to state it.
- On 9 of 3,000 days a model saved an invented date as a fact, with the court's order as its source, and the planning agent then reported it as proved. Now what a
  model saved proves nothing unless its paper says so.
- 200,000 further random days found nothing more.
