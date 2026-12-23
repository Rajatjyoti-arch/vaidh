"""Which saved effects an answer says it made. Shared by the verifier and the evaluator."""
from __future__ import annotations

import re

_CLAIM_WORDS = {"reminder": "calendar", "calendar": "calendar", "task": "task", "message": "outbox",
                "email": "outbox", "letter": "outbox"}
_DONE = r"\b(saved|created|scheduled|set|added|sent|recorded|booked|dispatched)\b"
_NOT_DONE = r"\b(not|no|never|without|awaiting|pending|needs?|requires?|cannot|will|would|once|unless|if)\b|n't"

# Extra care for `own_only`, where a wrong match would turn a good answer into a failed one.
_NO_CLAIM = (r"\b(nothing|none|neither|nor|unable|failed|refused|blocked|declined|withheld|propos\w+|draft\w*|"
             r"review|should|might|could|can be|may (be|have)|shall|to be|ready to|whether)\b")
_THIRD = r"(the )?(client|court|registry|counsel|lawyer|advocate|opponent|party|respondent|petitioner|sender)"
_OTHERS_ACT = (rf"\b({_THIRD}|he|she|they)( (has|had|have))?( \w+ly)? {_DONE}|\b{_DONE} by {_THIRD}\b|"
               rf"\b{_THIRD}'s (\w+ )?(email|message|letter)\b|\b(email|message|letter) (from|of|dated)\b")
# "the recorded approval", "the scheduled hearing" and "set out" report no effect.
_NOT_AN_ACT = r"\b(recorded|saved|scheduled|set) (approval|hearing|date|fact|memory|value)s?\b|\bset (out|down|aside|forth)\b"


def claimed_effects(answer: str, *, own_only: bool = False) -> list[tuple[str, str]]:
    """(word, effect kind) for each sentence saying something was saved or sent.

    `own_only` also drops proposals, possibilities and what somebody else did.
    """
    claims = []
    for sentence in re.split(r"(?<=[.!?;])\s+", answer.lower()):
        if own_only:
            sentence = sentence.replace("\u2019", "'")
            if re.search(f"{_NO_CLAIM}|{_OTHERS_ACT}", sentence):
                continue
            sentence = re.sub(_NOT_AN_ACT, " ", sentence)
        if re.search(_DONE, sentence) and not re.search(_NOT_DONE, sentence):
            claims += [(word, kind) for word, kind in _CLAIM_WORDS.items() if re.search(rf"\b{word}s?\b", sentence)]
    return claims
