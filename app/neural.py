"""Neural sentence embeddings, run locally: all-MiniLM-L6-v2 (Apache-2.0) as an 8-bit ONNX model on onnxruntime CPU.

Why ONNX and not PyTorch: the web service runs on a 512 MB free instance. onnxruntime plus a 23 MB model fits; PyTorch does not.
The model is loaded on first use and kept. If onnxruntime or the model file is missing, available() is False and callers fall back
to the lexical embedding; nothing here ever calls a network service.

Pipeline (the sentence-transformers recipe for this model): WordPiece tokenisation truncated to 256 tokens, the ONNX encoder,
attention-masked mean pooling of the last hidden state, then L2 normalization to a 384-dimension unit vector."""
import hashlib
import threading
from pathlib import Path

import numpy as np

DIR = Path(__file__).resolve().parent.parent / "models" / "all-MiniLM-L6-v2"
MODEL_FILE = DIR / "model_quint8_avx2.onnx"
NEURAL_MODEL = "all-MiniLM-L6-v2-onnx-quint8-384-v1"
DIM = 384
MAX_TOKENS = 256

_lock = threading.Lock()
_state: dict = {}


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except ImportError:
        return False
    return MODEL_FILE.is_file() and (DIR / "tokenizer.json").is_file()


def _load():
    with _lock:
        if "session" in _state:
            return _state["session"], _state["tok"]
        import onnxruntime as ort
        from tokenizers import Tokenizer
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1          # one request at a time on a shared free-tier CPU
        so.inter_op_num_threads = 1
        sess = ort.InferenceSession(str(MODEL_FILE), so, providers=["CPUExecutionProvider"])
        tok = Tokenizer.from_file(str(DIR / "tokenizer.json"))
        tok.enable_truncation(max_length=MAX_TOKENS)
        tok.enable_padding(pad_id=0, pad_token="[PAD]")
        _state.update(session=sess, tok=tok)
        return sess, tok


def embed_many(texts: list[str]) -> np.ndarray:
    """(n, 384) float32, rows L2-normalized. Raises ValueError for empty input text."""
    if any(not t or not t.strip() for t in texts):
        raise ValueError("text has no embeddable content")
    sess, tok = _load()
    enc = tok.encode_batch(texts)
    ids = np.array([e.ids for e in enc], dtype=np.int64)
    mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
    inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
    names = {i.name for i in sess.get_inputs()}
    hidden = sess.run(None, {k: v for k, v in inputs.items() if k in names})[0]
    m = mask[..., None].astype(np.float32)
    pooled = (hidden * m).sum(1) / np.clip(m.sum(1), 1e-9, None)
    return (pooled / np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12, None)).astype(np.float32)


def embed(text: str) -> list[float]:
    return embed_many([text])[0].tolist()


def model_sha256() -> str:
    return hashlib.sha256(MODEL_FILE.read_bytes()).hexdigest()
