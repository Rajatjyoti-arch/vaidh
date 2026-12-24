"""Whose text is it? Words, and the wording that tells that one text was copied from another."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache


def words(text: str) -> list[str]:
    """Lower-case tokens. NFKC folds PDF ligatures such as 'ﬁ'; offsets always refer to the original text."""
    return re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text).lower())


# Words that say nothing about whose text it is: function words, and the parts of a date.
_PLAIN = set("a an and any are as at be been but by can could did do does for from had has have he her his i if in into is it its may me my no not of "
             "on only or our she so such that the their them then there these they this those to under up was we were what when where which who will "
             "with would you your january february march april june july august september october november december".split())


@lru_cache(maxsize=4096)
def distinctive(text: str) -> frozenset[str]:
    """Long numbers except years, reference codes and telling five-word runs: finding one elsewhere means it was copied.

    A run stays inside a sentence, keeps its numbers whole and counts only with three telling words. "on 7 April 2026 and"
    stands in many papers and proves nothing.
    """
    whole = re.sub(r"(?<=\d),(?=\d)", "", text)  # 400,000 is one number
    found = {n for n in re.findall(r"\b\d{4,}\b", whole) if not re.fullmatch(r"(?:19|20)\d\d", n)}
    found |= {c.lower() for c in re.findall(r"\b[A-Za-z]+(?:-[A-Za-z]+)*-\d{3,}\b", text)}
    for sentence in re.split(r"[.!?](?=\s|$)", whole):
        tokens = re.findall(r"[a-z0-9]+", sentence.lower())
        telling = [t not in _PLAIN and not re.fullmatch(r"\d{1,2}|(?:19|20)\d\d", t) for t in tokens]
        found |= {" ".join(tokens[i:i + 5]) for i in range(len(tokens) - 4) if sum(telling[i:i + 5]) >= 3}
    return frozenset(found)
