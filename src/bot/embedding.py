"""Metni anlam vektörüne çevirir. Model bu bilgisayarda çalışır, metin dışarı gitmez."""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime
from huggingface_hub import snapshot_download
from tokenizers import Tokenizer

Embed = Callable[[Sequence[str]], list[list[float]]]

_MODEL = "BAAI/bge-m3"
_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
_MAX_TOKENS = 512
_BATCH_SIZE = 8
_PADDING_ID = 1


class BgeM3:
    """İlk kullanımda yaklaşık 2,3 GB model indirir, sonra diskteki kopyayı kullanır."""

    def __init__(self) -> None:
        folder = Path(snapshot_download(_MODEL, revision=_REVISION, allow_patterns=["onnx/*"]))
        self._tokenizer: Any = Tokenizer.from_file(str(folder / "onnx" / "tokenizer.json"))
        self._tokenizer.no_padding()
        self._tokenizer.enable_truncation(_MAX_TOKENS)
        self._session = onnxruntime.InferenceSession(folder / "onnx" / "model.onnx")

    def __call__(self, texts: Sequence[str]) -> list[list[float]]:
        tokens = [encoding.ids for encoding in self._tokenizer.encode_batch(list(texts))]
        vectors: list[list[float]] = [[] for _ in tokens]
        # Benzer uzunluktakiler birlikte işlenir; kısa metin uzun metnin dolgusunu taşımaz.
        order = sorted(range(len(tokens)), key=lambda index: len(tokens[index]))
        for start in range(0, len(order), _BATCH_SIZE):
            batch = order[start : start + _BATCH_SIZE]
            for index, vector in zip(batch, self._run([tokens[i] for i in batch]), strict=True):
                vectors[index] = vector
        return vectors

    def _run(self, tokens: list[list[int]]) -> list[list[float]]:
        ids = np.full((len(tokens), max(map(len, tokens))), _PADDING_ID, dtype=np.int64)
        mask = np.zeros_like(ids)
        for row, line in enumerate(tokens):
            ids[row, : len(line)] = line
            mask[row, : len(line)] = 1
        output = self._session.run(
            ["sentence_embedding"], {"input_ids": ids, "attention_mask": mask}
        )[0]
        unit = output / np.linalg.norm(output, axis=1, keepdims=True)
        return [[float(value) for value in vector] for vector in unit]
