Read-only audit complete (nothing changed, started, or fetched).

### Bugs

1. **Stuck `_working` lock** — `src/vaidh/web.py:235`. `thread.start()` sits inside `lines()`. If a client or middleware aborts before iterating the `StreamingResponse`, `work()` never runs and `_working` stays locked (every job and `/api/reset` returns 409 until restart). Fix: start `thread` before returning `StreamingResponse`.
2. **Start over leaks lost-reply state** — `web/app.js:408`. Unlike `become()` (`web/app.js:389`), reset does not clear `lost` or `options.lose`, so an action reusing an old id shows "The reply was lost" and the next save silently drops its reply. Fix: add `lost.clear(); options.lose = false;`.
3. **Race in `openSaved`** — `web/app.js:312`. Switching person while `/api/saved` is in flight appends the prior person's saved research into the new person's `#talk`. Fix: capture `const who = person;` and return if `who !== person`.
4. **Race and Back-button trap in `showSource`** — `web/app.js:108`. No `who !== person` check after `await text(ref)` (if the next person opens the same `ref`, the prior fetch can render). On 404, `go("#/")` pushes history over the bad `#/source/...`, so Back loops. Fix: guard `who !== person`, and on error use `history.replaceState(null, "", "#/"); route();`.
5. **Wrong read count in live steps** — `src/vaidh/web.py:208`. `seen["read"]` keys by `ref`, while `titles` dedupes by versionless title. Reading two versions of A shows `"Read A"`; adding B shows `"Read 3 documents"` with only `"A, B"` in `detail`. Fix: include version in `names` (as `src/vaidh/web.py:144` does).
6. **Research subheadings flattened in `/api/ask`** — `src/vaidh/citations.py:16`. `src/vaidh/workflow.py:538` emits `Findings`, `Missing evidence`, and `Suggested checks`, which are missing from `SECTIONS`, so `split()` lumps them as items inside `Court research` and inflates its count. Fix: add all three keys to `SECTIONS`.
7. **Skipped citation numbers** — `web/app.js:199`. `numbers.set(key, numbers.size + 1)` runs before `if (!name) return null;`, so an unavailable source burns a number and shifts later chips up. Fix: move `if (!name) return null;` above `numbers.set`.
8. **Prefix corruption and unformatted timestamps in `plain()`** — `web/app.js:213`. `names` is unsorted (unlike `src/vaidh/web.py:91`), so `doc:v1` corrupts `doc:v10`. Also `\b` never matches between `\d` and `T` in `2026-04-27T10:30:00+05:30`, leaving raw ISO timestamps. Fix: sort keys longest-first and match optional `T...` time (or format server-side).
9. **Focus dead end in source reader** — `web/app.js:128`. Opening hides the focused button (`hidden = true`) without focusing `.reader`; closing removes the Back button without restoring focus. Fix: focus `.paper` (already `tabindex="-1"` at `web/app.js:120`) on open, and restore the opener or first source button on close.
10. **Disabled menu focus and hidden focus ring** — `web/app.js:372` and `web/app.js:405`. When "Move the story on" is disabled, `menu()` calls `.focus()` on that disabled first button, dropping focus outside; `{ focusVisible: false }` hides the ring for keyboard users. Fix: query `button:not(:disabled), select` and drop `{ focusVisible: false }`.
11. **`/` shortcut focuses hidden composer** — `web/app.js:499`. Pressing `/` on `#/tested` or while a popover is open focuses `#question` even when hidden or behind a menu. Fix: guard with `!$("desk").hidden && !$("layer").childElementCount && !e.ctrlKey && !e.metaKey && !e.altKey`.
12. **Silent update errors and stale profile selection** — `web/app.js:322` / `src/vaidh/web.py:468` and `web/app.js:406` / `src/vaidh/web.py:180`. `update()` ignores `done.errors` and always toasts success; if `options.profile` lacks a key in env (or `state.profiles` is empty), the dropdown mismatches while still sending the stale profile. Fix: surface `done.errors` in the toast, and clear `options.profile` if absent from `state.profiles`.

### Dead code

13. **Unused helpers and wasted work in `ui.py`** — `src/vaidh/ui.py:164`, `src/vaidh/ui.py:301`, `src/vaidh/ui.py:407`, `src/vaidh/ui.py:491`, `src/vaidh/ui.py:548`. `case_title()` has no callers; `ui:research:{actor_id}` is never read; `web.source()` reads only `found["text"]` (making `_quote_entries()` and the quote scan dead); `web.case()` reads only `proposals` and `hearings` from `today_view()`. Fix: delete them or trim the returned dicts.
14. **Unused cache, CSS class, dict values, and API fields** — `web/app.js:24`, `web/app.js:50`, `web/app.js:432`, `src/vaidh/citations.py:16`. `cases` is cleared on every `become()`/`reset` so `cases.has(who)` never hits; `class="pair"` has no CSS rule (34px blank gutter); `SECTIONS` values are unread (duplicated by `GROUPS` at `web/app.js:188`); `today`, `person.role`, `trace[].seq`/`type`, `stopped`, and entry `sources` are sent but never read. Fix: remove them.

### Standard / browser replacements

15. **Unix-only `/dev/null` open** — `src/vaidh/lab.py:79`. Replace `open("/dev/null")` fallback with `rows = [r for r in csv.DictReader(h) ...] if table.exists()` (else `[]`).
16. **Perpetual rAF loop in `tie()`** — `web/app.js:155`. Runs every frame while a citation stays open (even idle or when `#thread` is `display:none` on mobile) and compares `strokeDashoffset !== "0"` as a string. Fix: use a boolean `settled` flag and trigger updates from `scroll` plus `ResizeObserver`.

### First-time visitor confusion

17. **Hidden demo controls and misleading login chip** — `web/index.html:33`, `web/app.js:401`, `web/app.js:484`. `#person` says `"Signed in as ..."` with no hint it switches viewpoints; "Move the story on" and "Start over" hide behind an unlabeled `...` button; "Lose the next reply" never says it demonstrates duplicate-save safety; `#/tested` has no visible Back button. Fix: label viewpoint/demo controls plainly, explain the simulated timeout, and add a Back button on `#tested`.
18. **Raw IDs and unexplained citation colors** — `src/vaidh/web.py:130`, `web/app.js:202`. Blocked actions show raw IDs (`matter-a-court-notice:v1`), and red vs grey citation chips carry no cue that red means exact matched text while grey is unverified. Fix: pass `stale` through `_plain()` and add `"exact quote"` / `"no quote matched"` to chip `title`.

### Suspected, turned out fine

- `finder()` modulo (`web/app.js:448`): `rows.length` is never 0.
- XSS/CSP/CSRF (`src/vaidh/web.py:509`, `web/app.js`): no HTML parsing, `trusted-types 'none'`, `X-VAIDH: 1`, `TrustedHostMiddleware`, and `no-store` on `/api/`.
- Dialog backdrop click (`web/app.js:378`): needed fallback without `closedby="any"`.
- Icons, CSS classes, Python imports: all 14 `<symbol>` icons, all CSS classes, and all Python imports in scope are used.
- `_fold()`/`locate()` (`src/vaidh/citations.py:63`): ligature/`ß` expansions map back to the original index accurately.
- `tests/test_web.py`: clean and matches the contracts audited.
