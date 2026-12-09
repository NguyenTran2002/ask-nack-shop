"""A tiny live check of VoyageEmbedder: 3 texts and 3 photos at 1,024 and 512 dimensions.

Run from the repo root: uv run reports/retrieval/scripts/voyage_smoke.py [photo-folder]
Reads VOYAGE_API_KEY from .env (never printed). Prints shapes, usage and one cross-modal check.
"""

import sys
from pathlib import Path

import numpy as np

from nackshop.config import get_settings
from nackshop.retrieval.embedder import VoyageEmbedder

folder = Path(sys.argv[1] if len(sys.argv) > 1 else "data/images/project")
photos = sorted(folder.glob("*.jpg"))[:3]
key = get_settings().voyage_api_key
assert key is not None, "VOYAGE_API_KEY is not set in .env"

texts = [
    "a wooden toy train set for toddlers",
    "an insulated steel water bottle",
    "a plush teddy bear",
]
for dim in (1024, 512):
    embedder = VoyageEmbedder(key.get_secret_value(), dim=dim)
    docs = np.array(embedder.embed_documents(texts))
    imgs = np.array(embedder.embed_images([p.read_bytes() for p in photos]))
    query = np.array(embedder.embed_query("a toy"))
    print(f"dim {dim}: docs {docs.shape}, photos {imgs.shape}, query {query.shape}")
    doc_norms = np.linalg.norm(docs, axis=1).round(3)
    img_norms = np.linalg.norm(imgs, axis=1).round(3)
    print("  norms (docs, photos):", doc_norms, img_norms)
    sims = imgs @ query / (np.linalg.norm(imgs, axis=1) * np.linalg.norm(query))
    print(
        "  cosine of the query 'a toy' with each photo:",
        dict(zip((p.stem for p in photos), sims.round(3), strict=True)),
    )
    print("  usage:", embedder.usage())
