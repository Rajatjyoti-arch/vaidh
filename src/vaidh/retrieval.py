"""Search the two saved retrieval sets, and map passages back onto clean_v1 court text.

Hit offsets belong to the RAG version of a judgment. Only `locate` produces clean_v1 offsets, by finding
the words again, never by moving an offset across versions.
"""
from __future__ import annotations

import hashlib
import math
import os
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache

import numpy as np

from . import config, data
from .runtime import words

_POOL = 100  # candidates each ranking contributes to fusion
_RRF = 60
_STATUS: dict = {"available": None, "reason": "not tried"}


@dataclass
class Hit:
    document_id: str
    title: str
    decision_date: str
    profile: str
    mode: str  # the mode actually used, which is "lexical" when the encoder is unavailable
    score: float
    chunk_id: str
    source_version: str  # rag_plain or rag_metadata
    start: int
    end: int
    text: str
    discovery_context: str | None = None  # generated prefix: never quote it as court text

    def to_dict(self) -> dict:
        return asdict(self)


def encoder_status() -> dict:
    return dict(_STATUS)


@lru_cache(maxsize=1)
def _load_encoder():
    """Local weights only, so a missing model is reported at once instead of starting a large download."""
    os.environ.setdefault("DISABLE_SAFETENSORS_CONVERSION", "1")  # otherwise a background thread calls the hub
    from sentence_transformers import SentenceTransformer

    settings = data.read_json("rag/encoder.json")
    return SentenceTransformer(settings["model_id"], revision=settings["compatible_query_encoder_revision"],
                               device="cpu", local_files_only=True)


@lru_cache(maxsize=1)
def _examples() -> dict[str, np.ndarray]:
    rows = data.read_jsonl("rag/query_examples.jsonl")
    saved = np.load(data.path("rag/query_embeddings.npy"), allow_pickle=False)
    return {row["query"]: saved[i] for i, row in enumerate(rows)}


def query_vector(query: str) -> np.ndarray | None:
    """Unit vector for a query: saved example, disk cache, then the encoder. None when none can supply it."""
    vector = _examples().get(query)
    if vector is None:
        revision = data.read_json("rag/encoder.json")["compatible_query_encoder_revision"]
        cached = config.STATE_DIR / "query_vectors" / f"{hashlib.sha256((revision + query).encode()).hexdigest()}.npy"
        if cached.exists():
            vector = np.load(cached, allow_pickle=False)
        else:
            try:
                vector = _load_encoder().encode(query, normalize_embeddings=True, convert_to_numpy=True)
            except Exception as error:  # missing package, weights or memory: retrieval must still work
                _STATUS.update(available=False, reason=f"{type(error).__name__}: {error}"[:200])
                return None
            _STATUS.update(available=True, reason="loaded")
            cached.parent.mkdir(parents=True, exist_ok=True)
            np.save(cached, vector)
    return vector / np.linalg.norm(vector)


@lru_cache(maxsize=None)
def _index(profile: str) -> tuple[dict[str, list[tuple[int, int]]], list[int]]:
    postings: dict[str, list[tuple[int, int]]] = {}
    lengths = []
    for row, chunk in enumerate(data.chunks(profile)):
        counts = Counter(words(chunk["text"]))
        lengths.append(sum(counts.values()))
        for term, count in counts.items():
            postings.setdefault(term, []).append((row, count))
    return postings, lengths


def _lexical(query: str, profile: str) -> np.ndarray:
    """BM25 (k1=1.5, b=0.75) over the passage text only, not the generated prefix."""
    postings, lengths = _index(profile)
    total, average = len(lengths), sum(lengths) / len(lengths)
    scores = np.zeros(total)
    for term in set(words(query)):
        rows = postings.get(term, [])
        idf = math.log(1 + (total - len(rows) + 0.5) / (len(rows) + 0.5))
        for row, count in rows:
            scores[row] += idf * count * 2.5 / (count + 1.5 * (0.25 + 0.75 * lengths[row] / average))
    return scores


def search(query: str, profile: str = "plain", k: int = 5, document_ids: list[str] | None = None,
           mode: str = "hybrid") -> list[Hit]:
    """Best passages, one per judgment family unless the search is restricted to named documents."""
    if profile not in ("plain", "metadata"):
        raise ValueError("profile must be plain or metadata")
    if mode not in ("hybrid", "dense", "lexical"):
        raise ValueError("mode must be hybrid, dense or lexical")
    if not query.strip() or k <= 0 or (document_ids is not None and not document_ids):
        return []
    vector = None if mode == "lexical" else query_vector(query)
    used = mode if vector is not None else "lexical"
    chunks = data.chunks(profile)
    wanted = None if document_ids is None else set(document_ids)
    allowed = [i for i, c in enumerate(chunks) if wanted is None or c["document_id"] in wanted]
    rankings = []
    if used != "lexical":
        dense = data.vectors(profile) @ vector
        rankings.append(sorted(allowed, key=lambda i: -dense[i]))
    if used != "dense":
        lexical = _lexical(query, profile)
        rankings.append(sorted((i for i in allowed if lexical[i] > 0), key=lambda i: -lexical[i]))
    if used == "hybrid":
        scores: dict[int, float] = {}
        for ranking in rankings:
            for rank, row in enumerate(ranking[:_POOL]):
                scores[row] = scores.get(row, 0.0) + 1 / (_RRF + rank + 1)
    else:
        only = dense if used == "dense" else lexical
        scores = {row: float(only[row]) for row in rankings[0]}
    judgments = data.judgments()
    per_group = 1 if wanted is None else max(1, -(-k // len(wanted)))
    taken: Counter = Counter()
    hits = []
    for row in sorted(scores, key=lambda i: (-scores[i], i)):
        chunk = chunks[row]
        record = judgments[chunk["document_id"]]
        group = record.get("case_family_id") if wanted is None else chunk["document_id"]
        if taken[group] >= per_group:
            continue
        taken[group] += 1
        hits.append(Hit(chunk["document_id"], record["title"], record["decision_date"], profile, used,
                        round(float(scores[row]), 6), chunk["chunk_id"], chunk["source_version"],
                        int(chunk["source_start"]), int(chunk["source_end"]), chunk["text"], chunk.get("context_text")))
        if len(hits) >= k:
            break
    return hits


_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def normalise(text: str) -> tuple[str, list[int]]:
    """Text without whitespace or ligatures, with the original index of every remaining character."""
    out, origin = [], []
    for index, char in enumerate(text):
        for folded in unicodedata.normalize("NFKC", char).translate(_FOLD).casefold():
            if not folded.isspace() and folded != "\u00ad":
                out.append(folded)
                origin.append(index)
    return "".join(out), origin


@lru_cache(maxsize=256)
def _normalised_judgment(document_id: str) -> tuple[str, list[int]]:
    return normalise(data.source_text(document_id))


def locate(document_id: str, quote: str) -> dict | None:
    """Find the whole quote in the clean_v1 text. Short or altered quotes return None."""
    if document_id not in data.judgments() or not isinstance(quote, str):
        return None
    needle = normalise(quote)[0]
    haystack, origin = _normalised_judgment(document_id)
    found = haystack.find(needle) if len(needle) >= 12 else -1
    if found < 0:
        return None
    start, end = origin[found], origin[found + len(needle) - 1] + 1
    return {"document_id": document_id, "source_version": "clean_v1", "start": start, "end": end,
            "text": data.source_text(document_id)[start:end]}
