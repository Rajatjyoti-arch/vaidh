"""Draws the header and the charts of the README: python start.py run docs/figures.py

Every number is copied from a table in the documents; `source` says which one, and stands under the chart.
"""

from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parent / "images"
INK, SOFT, LINE, PAPER, EMPTY, RED = "#1b1a17", "#625f57", "#d9d5ca", "#fbfaf6", "#e9e5da", "#8e2430"
OURS, OTHER = "#2f5d9b", "#b8862d"  # told apart with every common colour blindness, and always labelled
SERIF, SANS = "Georgia, 'Source Serif 4', 'Times New Roman', serif", "Inter, 'Segoe UI', Helvetica, Arial, sans-serif"
WIDTH = 920


def text(
    x: float, y: float, words: object, size: int = 15, color: str = INK, anchor: str = "start", bold: bool = False, font: str = SANS
) -> str:
    weight = ' font-weight="600"' if bold else ""
    return f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" fill="{color}" text-anchor="{anchor}"{weight}>{escape(str(words))}</text>'


def box(x: float, y: float, w: float, h: float, color: str, extra: str = "") -> str:
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}" {extra}/>'


def bar(x: float, y: float, w: float, h: float, color: str) -> str:
    """Square at the start, round at the end of the value."""
    if w <= 0:
        return box(x, y, 2, h, color)
    r = min(4, w)
    return f'<path d="M{x} {y}h{w - r}q{r} 0 {r} {r}v{h - 2 * r}q0 {r} -{r} {r}h-{w - r}z" fill="{color}"/>'


def save(name: str, height: float, title: str, below: str, source: str, parts: list[str]) -> None:
    frame = box(0.5, 0.5, WIDTH - 1, height - 1, PAPER, f'rx="10" stroke="{LINE}"')
    head = [text(32, 44, title, 22, font=SERIF, bold=True), text(32, 70, below, 14, SOFT)]
    foot = text(32, height - 20, source, 12, SOFT)
    label = escape(f"{title}. {below}")
    (OUT / f"{name}.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{label}"><title>{label}</title>'
        + "\n".join([frame, *head, *parts, foot])
        + "</svg>\n",
        encoding="utf-8",
        newline="\n",
    )


def key(y: float, *names: tuple[str, str]) -> list[str]:
    parts, x = [], 32
    for name, color in names:
        parts += [box(x, y - 11, 12, 12, color, 'rx="2"'), text(x + 19, y, name, 14)]
        x += 60 + 9 * len(name)
    return parts


def squares(x: float, y: float, full: int, of: int, color: str) -> list[str]:
    return [box(x + i * 28, y, 24, 24, color if i < full else EMPTY, 'rx="3"') for i in range(of)]


def reading() -> None:
    rows = [("Right judgment found", 13, SOFT), ("Right paragraph shown, before", 4, OTHER), ("Right paragraph shown, now", 8, OURS)]
    parts = []
    for i, (name, n, color) in enumerate(rows):
        y = 100 + i * 42
        parts += [text(32, y + 17, name), *squares(300, y, n, 14, color), text(714, y + 18, f"{n} of 14", 16, bold=True)]
    parts.append(text(32, 252, "Then the same two court questions again: key passages quoted, of 13", 15, bold=True))
    parts += key(280, ("before", OTHER), ("now", OURS))
    for i, (name, before, now) in enumerate([("Search once", 1, 3), ("Search again", 1, 4), ("With a challenger", 1, 6)]):
        y = 300 + i * 48
        parts.append(text(32, y + 23, name))
        for k, (n, color) in enumerate(((before, OTHER), (now, OURS))):
            parts += [bar(300, y + k * 19, n * 60, 17, color), text(308 + n * 60, y + 14 + k * 19, n, 14)]
    save(
        "reading",
        482,
        "The AI could not quote what it never saw",
        "Three practice questions with 14 key passages in judgments; counted without any AI",
        "Search on the plain index, Gemini 3.5 Flash-Lite. Source: docs/DEEPER_QUESTIONS.md, question 6",
        parts,
    )


def exams() -> None:
    parts = key(102, ("One agent", OTHER), ("Ours: plans when needed, code checks", OURS))
    rows = [
        ("Gemini 3.5 Flash-Lite", "no difference shown", 8, 11),
        ("Gemini 3.1 Flash-Lite", "no difference shown", 10, 10),
        ("Qwen 3.8 27B", "no difference shown", 9, 9),
        ("gpt-oss-20b, the smallest", "ours is better, p = 0.008", 1, 9),
    ]
    for i, (name, verdict, one, ours) in enumerate(rows):
        y = 128 + i * 62
        parts += [text(32, y + 17, name), text(32, y + 36, verdict, 13, SOFT)]
        for k, (n, color) in enumerate(((one, OTHER), (ours, OURS))):
            parts += [bar(250, y + k * 22, n * 46, 20, color), text(260 + n * 46, y + 16 + k * 22, f"{n} of 12", 14)]
    save(
        "exams",
        412,
        "Ours helps most on the smallest model",
        "Requests solved, of 12 that nobody had seen. One run per case, so a few cases can be chance",
        "Submitted version, freeze-9. Source: experiments/sealed/RESULTS.md",
        parts,
    )


def lessons() -> None:
    parts = []
    rows = [("Three rules taken away", 3, SOFT), ("The same, with its own lessons", 9, OURS), ("All rules, written by hand", 11, SOFT)]
    for i, (name, n, color) in enumerate(rows):
        y = 98 + i * 44
        parts += [text(32, y + 17, name), *squares(300, y, n, 12, color), text(658, y + 18, f"{n} of 12", 16, bold=True)]
    save(
        "lessons",
        268,
        "It learned from its own failures, but not everything",
        "Four new requests, three runs each. Lessons from successful work had changed nothing (2 of 5, and 2 of 5)",
        "Gemini 3.1 Flash-Lite. Source: docs/DEEPER_QUESTIONS.md, question 4",
        parts,
    )


def noticing() -> None:
    parts = [text(300, 104, "Needed steps found in time, of 15", 14, bold=True), text(640, 104, "AI replies while watching", 14, bold=True)]
    for i, (name, detail, found, calls) in enumerate(
        [
            ("Reactive", "waits for a question", 0, 0),
            ("Proactive", "checks after every change", 12, 28),
            ("Adaptive", "checks only when it matters", 12, 23),
        ]
    ):
        y = 122 + i * 52
        color = OURS if name == "Adaptive" else SOFT
        parts += [text(32, y + 14, name, bold=True), text(32, y + 33, detail, 13, SOFT)]
        parts += [bar(300, y + 4, found * 20, 22, color), text(310 + found * 20, y + 21, found, 15)]
        parts += [bar(640, y + 4, calls * 7, 22, color), text(650 + calls * 7, y + 21, calls, 15)]
    save(
        "noticing",
        322,
        "Checking only when it matters finds the same, and saves a little",
        "Three stories whose papers arrive one after the other, one of them never seen before",
        "Submitted version, Gemini 3.5 Flash-Lite. Gemini 3.1 Flash-Lite: 0, 13, 13 steps and 0, 29, 23 replies. Source: experiments/sealed/RESULTS.md",
        parts,
    )


def judges() -> None:
    parts = [
        text(300, 104, "Bad runs caught, of 11", 14, bold=True),
        text(690, 104, "AI calls", 14, bold=True),
        text(790, 104, "False alarms", 14, bold=True),
    ]
    rows = [
        ("Final answer only", 3, 0, 0),
        ("Code checks what was saved", 9, 0, 0),
        ("AI judge", 10, 16, 0),
        ("Code first, AI judge for the rest", 11, 7, 1),
    ]
    for i, (name, caught, calls, alarms) in enumerate(rows):
        y = 118 + i * 38
        parts += [text(32, y + 18, name), *squares(300, y, caught, 11, OURS if i == 3 else SOFT)]
        parts += [text(618, y + 18, caught, 16, bold=True), text(690, y + 18, calls, 15), text(790, y + 18, alarms, 15)]
    save(
        "judges",
        316,
        "A right answer can hide a bad run",
        "Sixteen saved runs, judged in four ways. Seven of the eleven bad ones only look good",
        "Source: docs/COMPARISONS.md and results/SUMMARY.md, evaluators",
        parts,
    )


def attacks() -> None:
    parts = key(102, ("before the hole was closed", OTHER), ("now", OURS))
    rows = [
        ("A hostile AI gets a private word into a shared record", 3000),
        ("A damaged reply crashes the program", 309),
        ("A client reads an internal title", 31),
        ("An invented date is reported as proved", 9),
    ]
    for i, (name, before) in enumerate(rows):
        y = 122 + i * 46
        parts += [
            text(32, y + 20, name),
            bar(460, y, before / 3000 * 330, 14, OTHER),
            text(468 + before / 3000 * 330, y + 12, f"{before:,}", 13),
        ]
        parts += [bar(460, y + 17, 0, 14, OURS), text(468, y + 29, 0, 13)]
    save(
        "attacks",
        340,
        "It was not zero from the start",
        "Simulated days of work, of 3,000, on which the attack succeeded. Other random days can still find something",
        "Source: docs/DECISIONS.md. The attacks run on your computer too: python start.py review",
        parts,
    )


def header() -> None:
    """The red thread of the app: from a claim to the exact words that support it."""
    w, h = 1200, 340
    parts = [box(0, 0, w, h, "#f3f1ec", 'rx="14"'), f'<path d="M14 0H470V{h}H14a14 14 0 0 1-14-14V14A14 14 0 0 1 14 0z" fill="#100f0d"/>']
    parts += [
        text(52, 122, "Vaidh", 72, "#f6f4ef", font=SERIF),
        text(54, 172, "A legal-matter assistant", 23, "#d8d4ca", font=SERIF),
        text(54, 202, "that shows its evidence", 23, "#d8d4ca", font=SERIF),
        text(54, 270, "The model reads and writes.", 16, "#a9a498"),
        text(54, 294, "Code decides what is allowed.", 16, "#a9a498"),
    ]
    for x, width in ((510, 300), (860, 300)):
        parts.append(box(x, 36, width, h - 72, "#fff", f'rx="8" stroke="{LINE}"'))
    parts += [text(536, 72, "The answer", 15, SOFT, font=SERIF), text(886, 72, "The judgment", 15, SOFT, font=SERIF)]
    grey = lambda x, y, *widths: [box(x, y + 22 * i, n, 8, EMPTY, 'rx="4"') for i, n in enumerate(widths)]
    parts += grey(536, 94, 240, 220, 246, 150) + grey(536, 218, 246, 200, 230)
    parts += grey(886, 94, 246, 232) + grey(886, 224, 246, 216, 238)
    parts += [box(884, 134, 250, 22, "#f7e9ab", 'rx="3"'), box(884, 160, 170, 22, "#f7e9ab", 'rx="3"')]
    parts += [box(890, 141, 236, 8, "#b9a65c", 'rx="4"'), box(890, 167, 156, 8, "#b9a65c", 'rx="4"')]
    parts += [box(696, 152, 24, 22, RED, 'rx="4"'), text(708, 168, 1, 14, "#fff", "middle", True)]
    parts += [
        f'<path d="M720 163C800 163 800 145 884 145" fill="none" stroke="{RED}" stroke-width="2.5"/>',
        f'<circle cx="884" cy="145" r="5" fill="{RED}"/>',
    ]
    label = "Vaidh, a legal-matter assistant that shows its evidence. The model reads and writes. Code decides what is allowed."
    (OUT / "header.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="{label}"><title>{label}</title>'
        + "\n".join(parts)
        + "</svg>\n",
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    for draw in (header, reading, exams, lessons, noticing, judges, attacks):
        draw()
