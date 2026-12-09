"""The CLIP baseline: embed the 2020 catalog locally with OpenAI's CLIP ViT-B/32 (512 dimensions).

Same three kinds of vectors as `embed_catalog.py` (docs, photos, heldout), cached in chunks under
data/embeddings/clip-vit-b32/. Free: no key, no network once the weights are downloaded.

CLIP's text encoder reads at most 77 tokens, so a long document is cut off after its first lines
(the title and the start of the category path). That limit is part of the baseline, and the report
says so.

Run from the repo root (needs `uv sync --group clip`):
    uv run --group clip reports/retrieval/scripts/embed_clip.py
"""

import io
import time
from pathlib import Path

import numpy as np
import open_clip
import pandas as pd
import torch
from PIL import Image

from nackshop.catalogs.document import render_document
from nackshop.catalogs.project import build_project_records

MODEL, WEIGHTS = "ViT-B-32", "openai"
CHUNK = 128
OUT = Path("data/embeddings/clip-vit-b32")


def chunked(items: list, size: int):
    for start in range(0, len(items), size):
        yield start // size, items[start : start + size]


class ClipEmbedder:
    """Unit-length CLIP vectors for texts (cut at 77 tokens) and photos (bytes)."""

    def __init__(self):
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(
            MODEL, pretrained=WEIGHTS, device=self.device
        )
        self.model.eval()
        self.tokenizer = open_clip.get_tokenizer(MODEL)

    @torch.no_grad()
    def texts(self, texts: list[str]) -> np.ndarray:
        tokens = self.tokenizer(texts).to(self.device)  # truncates to 77 tokens
        vectors = self.model.encode_text(tokens)
        return torch.nn.functional.normalize(vectors, dim=-1).cpu().numpy().astype(np.float32)

    @torch.no_grad()
    def images(self, photos: list[bytes]) -> np.ndarray:
        batch = torch.stack(
            [self.preprocess(Image.open(io.BytesIO(p)).convert("RGB")) for p in photos]
        ).to(self.device)
        vectors = self.model.encode_image(batch)
        return torch.nn.functional.normalize(vectors, dim=-1).cpu().numpy().astype(np.float32)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    clip = ClipEmbedder()
    records = build_project_records(pd.read_parquet("data/raw/2020/0000.parquet"))
    docs = [(r.id, render_document(r)) for r in records]
    photos = [
        (r.id, Path(f"data/images/project/{r.id}.jpg"))
        for r in records
        if Path(f"data/images/project/{r.id}.jpg").exists()
    ]
    heldout = sorted((p.stem, p) for p in Path("data/heldout/project-2020").glob("*.jpg"))
    print(
        f"device {clip.device}: {len(docs):,} documents, {len(photos):,} photos, "
        f"{len(heldout):,} held-out photos"
    )

    start = time.monotonic()
    jobs = (
        ("docs", docs, lambda batch: clip.texts([text for _, text in batch])),
        ("photos", photos, lambda batch: clip.images([p.read_bytes() for _, p in batch])),
        ("heldout", heldout, lambda batch: clip.images([p.read_bytes() for _, p in batch])),
    )
    for kind, items, embed in jobs:
        for index, batch in chunked(items, CHUNK):
            target = OUT / f"{kind}-{index:05d}.npz"
            if target.exists():
                continue
            np.savez(target, ids=np.array([i for i, _ in batch]), vectors=embed(batch))
            done = min((index + 1) * CHUNK, len(items))
            print(
                f"[{time.monotonic() - start:6.0f} s] {kind}: {done:,}/{len(items):,}", flush=True
            )
    print("done")


if __name__ == "__main__":
    main()
