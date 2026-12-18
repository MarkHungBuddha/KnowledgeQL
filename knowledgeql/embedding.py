"""Offline embeddings. Only LocalE5 construction requires the optional packages."""

import math
import sqlite3
from pathlib import Path
from typing import Protocol, Sequence

import sqlite_vec


class Encoder(Protocol):
    dimensions: int

    def query(self, text: str) -> Sequence[float]: ...
    def passage(self, text: str) -> Sequence[float]: ...


def vector(values: Sequence[float], dimensions: int) -> bytes:
    norm = math.hypot(*values)
    if len(values) != dimensions or not 0 < norm < math.inf:
        raise ValueError("Expected a finite nonzero vector of the index dimension")
    return sqlite_vec.serialize_float32([v / norm for v in values])


def rebuild_index(db: sqlite3.Connection, encoder: Encoder) -> None:
    """Replace vectors atomically on a trusted writer with sqlite-vec loaded."""
    db.execute("SAVEPOINT fq_index")
    try:
        db.execute("DELETE FROM memories_vec")
        for key, content in db.execute("SELECT id, content FROM memories"):
            blob = vector(encoder.passage(content), encoder.dimensions)
            db.execute("INSERT INTO memories_vec(rowid, embedding) VALUES (?, ?)", (key, blob))
    except BaseException:
        db.execute("ROLLBACK TO fq_index")
        raise
    finally:
        db.execute("RELEASE fq_index")


class LocalE5:
    """Xenova/multilingual-e5-small using local ONNX files only."""

    dimensions = 384

    def __init__(self, directory: Path | str):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        root = Path(directory)
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json")).compile()
        self.session = ort.InferenceSession(
            str(root / "onnx/model_quantized.onnx"), providers=["CPUExecutionProvider"]
        )

    def _encode(self, text: str) -> list[float]:
        import numpy as np

        tokens = self.tokenizer.encode(text)
        # Preserve the final separator when truncating to E5's context window.
        ids = np.asarray([tokens.ids[:-1][:511] + tokens.ids[-1:]], dtype=np.int64)
        inputs = dict(input_ids=ids, attention_mask=np.ones_like(ids),
                      token_type_ids=np.zeros_like(ids))
        hidden = self.session.run(None, inputs)[0]
        return hidden[0].mean(axis=0).tolist()

    def query(self, text: str) -> list[float]:
        return self._encode("query: " + text)

    def passage(self, text: str) -> list[float]:
        return self._encode("passage: " + text)
