# Design of the app

**One screen.** A black index on the left is a tree: the open case with its new question, sources
and earlier questions, then the other cases. What belongs to the whole app stands at its foot.
The page beside it is warm grey with white cards: the assistant, and what needs you. Opening a source places it next to the
answer, so a claim and its proof are read together.

**Home is a shelf of volumes.** It greets the person, says in one sentence what waits and what is heard next over all their cases,
and shows each case as a cloth-bound volume, as in any law office. A volume is as thick as
its papers, keeps its colour in the index, and has a red ribbon when something waits for approval. Pointing at one turns it to
show its cover, and pressing it opens the cover. A case has its own papers, questions, memory and work list, and the assistant is
given that case alone. Two invented sample cases show this; the supplied case is unchanged.

![Home: three cases as cloth-bound volumes on a shelf, one of them open, with a red ribbon because an action waits for approval.](images/home.png)

**The question box** says where the work happens, on which case, in which way and with which model. The ways of working are the
four orchestrations of Task 1 beside the everyday assistant. A planned answer shows one bar per task at its real start and end, so
work done at the same time can be seen.

**The red thread.** Indian case files are tied with red tape. Pressing a citation draws a red thread from the claim to the
exact words that support it, and marks them. The app draws it only when those words were found in the source by code.
A source that is named without a matching sentence opens with a warning and no mark.

**Restraint.** White cards on warm grey, thin lines and space, in the manner of professional legal tools such as Harvey. No glass, and
shadows or gradients only on the shelf of matters and on menus. A large serif number is the only ornament, and a black button appears only where someone has to act.

**Type.** A serif (New York or Source Serif) for headings and for the words of documents. A plain sans (San Francisco or Inter) for
everything the app says. Fonts are served from `web/fonts`; nothing is fetched from the internet.

**Colour.** Black, white, warm grey, and slate for our own results in a chart. Dark red is for the thread, for warnings and for the ribbon on a matter that waits for an approval, and dark
amber only for what waits. A colour never carries meaning without words. Text has a contrast of about 4.5 to 1 or more.

**Motion** is short and only answers an action: the thread is drawn, the marked words are filled in, a new paper is lit for a moment.
It respects the settings for less motion and more contrast.

**Navigation.** Breadcrumbs, working back and forward buttons, `Ctrl K` to find or do anything, `/` to write, `Esc` to go back.

**Speed and cost.** The answer appears before its quotes are matched. Greetings, and a question already answered since anything last
changed, use no model. Papers are sent in one steady order, so that the provider can reuse the start of the previous request; the
page shows how many tokens were reused. The browser keeps a document in memory, never on disk, and clears it when the person changes.

**Voice.** The assistant answers in the manner it is asked: casual or formal, in English, Hindi or a mix. A quick question gets a
quick answer, a formal request a memo with titles and a comparison table. It is free in wording and shape only. Facts come from
the papers, and code still looks up every quote letter for letter.

**Safety.** Text from documents, people and the model is only ever set as text, never parsed as HTML. The page may load only
its own files, and the server refuses requests that did not come from it.
