"""Read-only access to the supplied data pack.

The two scoring-only files cannot be opened here. Only vaidh.evaluation may read them.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from . import config

EVALUATION_ONLY = {"expected.json", "reference_evidence.json"}
UNITS = [
    "metadata",
    "document_type",
    "ner",
    "citations",
    "rhetorical_roles",
    "extractive_summaries",
    "abstractive_summaries",
    "conclusions",
]


def path(relative: str) -> Path:
    target = config.DATA_DIR / relative
    if target.name in EVALUATION_ONLY:
        raise PermissionError(f"{target.name} is for scoring only")
    return target


def read_json(relative: str) -> Any:
    return json.loads(path(relative).read_text())


def read_jsonl(relative: str) -> list[dict]:
    with path(relative).open() as handle:
        return [json.loads(line) for line in handle if line.strip()]


@lru_cache(maxsize=None)
def _by_id(relative: str) -> dict[str, dict]:
    return {row["document_id"]: row for row in read_jsonl(relative)}


def judgments() -> dict[str, dict]:
    return _by_id("documents/judgments.jsonl")


@lru_cache(maxsize=1)
def unit_catalogue() -> list[dict]:
    """What each of the eight supplied analyses contains, in the words of their own manifest."""
    return [{"unit_id": u["unit_id"], "contains": u["description"]} for u in read_json("units/manifest.json")["units"]]


def unit(unit_id: str, document_id: str) -> dict:
    """One saved NLP output with its identity and source hash. Model-generated, so not checked truth."""
    if unit_id not in UNITS:
        raise ValueError(f"unknown unit {unit_id}; choose from {UNITS}")
    row = _by_id(f"annotations/{unit_id}.jsonl")[document_id]
    return {"unit_id": unit_id, **row}


def source_text(document_id: str, source_version: str = "clean_v1") -> str:
    """Full court text for a capture. Offsets are only valid within the same source_version."""
    files = {
        "clean_v1": "documents/judgments.jsonl",
        "rag_plain": "rag/plain/documents.jsonl",
        "rag_metadata": "rag/metadata/documents.jsonl",
    }
    return _by_id(files[source_version])[document_id]["text"]


@lru_cache(maxsize=None)
def chunks(profile: str) -> list[dict]:
    return read_jsonl(f"rag/{profile}/chunks.jsonl")


@lru_cache(maxsize=None)
def vectors(profile: str) -> np.ndarray:
    """Row i belongs to chunks(profile)[i]. Rows are normalised for cosine similarity."""
    matrix = np.load(path(f"rag/{profile}/embeddings.npy"), allow_pickle=False)
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)
