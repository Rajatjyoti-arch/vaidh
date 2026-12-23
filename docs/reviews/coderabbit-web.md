# CodeRabbit review of the web app, 23 December 2026

CLI review of all commits of the new app (`coderabbit review --committed`). It raised 12 confirmed and 6 unverified points.
The six were tested by hand before anything was changed.

| Point | Verdict | Result |
|---|---|---|
| An approved action that changes later could not be approved again | Real, major | Fixed, tested |
| A draft question stayed on screen after switching person | Real, major | Fixed, checked in the browser |
| Highlights shift when a file contains an emoji | Real (was unverified) | Fixed, checked in the browser |
| Reading the case during "Start over" can fail | Real (was unverified), reproduced once in 36 reads | Fixed, tested |
| A PDF over 60 pages was cut without a word | Real | Refused with a message, tested |
| A reused answer ignored approvals and the date | Real | Fixed, tested |
| An answer could be kept although someone approved meanwhile | Real | Not kept any more |
| "Aster v. Horizon" and "Pvt. Ltd." were split as sentences | Real | Fixed, tested |
| A quote could match inside a word | Real | Whole words only, tested |
| An upload did not say when the AI review failed | Real | Shown to the team only, tested |
| Two late replies could act on a page already left | Real | Fixed |
| A source replaced while being read did not say so | Real | Refreshed |
| Two toolbar buttons lacked names on small screens | No longer applies | That toolbar is gone |
| Other facts could be shown as a hearing | Refuted | Only the hearing record carries a date and time |
| Sources without a version would hide a hearing | Refuted | The app always stores versions |
| Two current hearings could exist | Refuted | One record is always replaced |
| Documents with other version names | Refuted | All versions are numbered |
