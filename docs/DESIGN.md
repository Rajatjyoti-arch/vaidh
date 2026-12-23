# Design of the app

**One screen:** sources on the left, the assistant in the middle, what needs you on the right. Opening a source moves the
work aside, so a claim and its proof are read together.

**The red thread.** Indian case files are tied with red tape. Pressing a citation draws a red thread from the claim to the
exact words that support it, and marks them. The app draws it only when those words were found in the source by code.
A source that is named without a matching sentence opens with a warning and no mark.

**Materials.** One layer of frosted glass over a still, lit background. Glass never sits on glass, except for a menu or
sheet above everything. Documents are solid paper: evidence should be the sharpest thing on the page.

**Type.** The app speaks in the system font (San Francisco on Apple devices, Inter elsewhere). Documents speak in a serif
(New York or Source Serif). Fonts are served from `web/fonts`; nothing is fetched from the internet.

**Colour.** Green is for actions and for what is settled. Red is for the thread, conflicts and warnings. Amber is for what
waits or is not certain. A colour never carries meaning without words.

**Motion** follows the action that caused it: a source slides in from the list, a saved action is stamped, a new paper
drops into place. It respects the settings for less motion, less transparency and more contrast.

**Navigation.** Breadcrumbs, working back and forward buttons, `Ctrl K` to find or do anything, `/` to write, `Esc` to go back.

**Speed.** The answer appears before its quotes are matched. A document is fetched when the pointer reaches it and is then
kept in memory, never on disk, and is cleared when the person changes. Results are added up once per change of the files.

**Safety.** Text from documents, people and the model is only ever set as text, never parsed as HTML. The page may load only
its own files, and the server refuses requests that did not come from it.
