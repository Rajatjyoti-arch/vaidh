# Design of the app

**One screen:** sources on the left, the assistant in the middle, what needs you on the right. Opening a source moves the
work aside, so a claim and its proof are read together.

**The red thread.** Indian case files are tied with red tape. Pressing a citation draws a red thread from the claim to the
exact words that support it, and marks them. The app draws it only when those words were found in the source by code.
A source that is named without a matching sentence opens with a warning and no mark.

**Materials.** One layer of frosted glass over a wallpaper with clear shapes: they are sharp in the gaps and soft behind a panel,
which is what makes it read as glass. Glass never sits on glass, except for a menu or sheet above everything. Documents are solid
paper in every look: evidence should be the sharpest thing on the page.

**Type.** The app speaks in the system font (San Francisco on Apple devices, Inter elsewhere). Documents speak in a serif
(New York or Source Serif). Fonts are served from `web/fonts`; nothing is fetched from the internet.

**Colour.** Four looks: Night (the default), Sky, Graphite and Sunset. In each, one accent is for actions, red is for the thread and
for warnings, and amber is for what waits or is not certain. A colour never carries meaning without words. Text was measured against
the least favourable point behind it and has a contrast of at least 4.5 to 1 in all four.

**Motion** follows the action that caused it: a source slides in from the list, a saved action is stamped, a new paper
drops into place. It respects the settings for less motion, less transparency and more contrast.

**Navigation.** Breadcrumbs, working back and forward buttons, `Ctrl K` to find or do anything, `/` to write, `Esc` to go back.

**Speed and cost.** The answer appears before its quotes are matched. Greetings, and a question already answered since anything last
changed, use no model. Papers are sent in one steady order, so that the provider can reuse the start of the previous request; the
page shows how many tokens were reused. A document is kept in memory, never on disk, and cleared when the person changes.

**Safety.** Text from documents, people and the model is only ever set as text, never parsed as HTML. The page may load only
its own files, and the server refuses requests that did not come from it.
