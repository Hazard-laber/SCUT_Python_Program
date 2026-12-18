"""CPU inference for sentence-transformers/all-MiniLM-L6-v2.

After installing requirements run python -m src.semantic once, then start
run_web.py as usual. HF_ENDPOINT overrides the download host. Inference
never downloads files. Set SCUT_SBERT=0 to use the BM25/LSA fallback.
"""
from functools import lru_cache
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

ROOT = Path(__file__).resolve().parents[1] / ".models"
REV = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
FILES = {
    "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}


def verify(download=False):
    ROOT.mkdir(exist_ok=True)
    for name, sha in FILES.items():
        path = ROOT / Path(name).name
        if not path.exists() and download:
            import requests
            host = os.getenv("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
            url = f"{host}/sentence-transformers/all-MiniLM-L6-v2/resolve/{REV}/{name}"
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            if hashlib.sha256(r.content).hexdigest() != sha:
                raise ValueError(f"Invalid download: {name}")
            path.write_bytes(r.content)
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"Model checksum mismatch: {name}")


class Encoder:
    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        verify()
        self.tokenizer = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
        self.tokenizer.enable_padding()
        self.tokenizer.enable_truncation(max_length=256)
        config = ort.SessionOptions()
        config.intra_op_num_threads = 4
        self.session = ort.InferenceSession(str(ROOT / "model.onnx"), config,
                                            providers=["CPUExecutionProvider"])

    def encode(self, texts):
        tokens = self.tokenizer.encode_batch(texts)
        inputs = {key: np.asarray([getattr(t, attr) for t in tokens], dtype=np.int64)
                  for key, attr in (("input_ids", "ids"), ("attention_mask", "attention_mask"),
                                    ("token_type_ids", "type_ids"))}
        hidden = self.session.run(None, inputs)[0]
        mask = inputs["attention_mask"][:, :, None].astype(np.float32)
        pooled = (hidden * mask).sum(axis=1) / mask.sum(axis=1)
        return pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9)

    @lru_cache(maxsize=128)
    def query(self, text):
        return self.encode([text])[0]


class Index:
    def __init__(self, articles):
        self.encoder = Encoder()
        digest = hashlib.sha256((REV + ":chunks-v2").encode())
        texts, starts = [], []
        for doc in articles:
            digest.update(repr((doc.article_id, doc.title, doc.content)).encode())
            starts.append(len(texts))
            texts.append(doc.title)
            words = doc.content.split()
            for i in range(0, len(words), 36):
                texts.append(" ".join(words[i:i+52]))
                if i+52 >= len(words):
                    break
        self.starts = np.asarray(starts)
        path = ROOT / (digest.hexdigest() + ".npy")
        if path.exists():
            self.vectors = np.load(path, allow_pickle=False)
        else:
            self.vectors = np.vstack([self.encoder.encode(texts[i:i+12])
                                      for i in range(0, len(texts), 12)])
            with NamedTemporaryFile(dir=ROOT, delete=False) as tmp:
                np.save(tmp, self.vectors)
            os.replace(tmp.name, path)

    def scores(self, text):
        sims = self.vectors @ self.encoder.query(text)
        # Balance the strongest passage with title-level context.
        best = np.maximum.reduceat(sims, self.starts)
        return (0.88 * best + 0.12 * sims[self.starts]).clip(0, 1)


if __name__ == "__main__":
    verify(download=True)
    from src.search import DATABASE_FILE, load_articles
    index = Index(load_articles(DATABASE_FILE)[0])
    print("Indexed articles:", len(index.starts))
