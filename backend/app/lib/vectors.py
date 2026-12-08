"""Pure vector helpers shared by storage and services.

Nothing here touches the database or a client, so storage can use it without
importing the service layer.
"""

from __future__ import annotations

import json
import math


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def normalize_similarity(sim: float) -> float:
    # cosine similarity in [-1, 1] -> [0, 1]
    return max(0.0, min((sim + 1.0) / 2.0, 1.0))


def vector_to_pg_literal(vec: list[float]) -> str:
    # pgvector accepts '[1,2,3]' style literals
    return "[" + ",".join(f"{v:.8f}" for v in vec) + "]"


def vector_to_json(vec: list[float]) -> str:
    return json.dumps(vec)


def vector_from_json(value: str) -> list[float]:
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return [float(x) for x in parsed] if isinstance(parsed, list) else []
