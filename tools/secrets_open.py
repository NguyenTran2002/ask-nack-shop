# /// script
# requires-python = ">=3.12"
# dependencies = ["cryptography>=43"]
# ///
"""Decrypt a file made by secrets_seal.py and merge its keys into .env, printing no values.

Usage (from the repo root):

    uv run tools/secrets_open.py <file.env.enc> [--env .env]

The passphrase comes from NACK_SECRET_PASSPHRASE if set; otherwise the script asks for it with a
hidden prompt (run it in a terminal for that). Existing keys in .env are replaced, other lines kept.
Only key names are printed; .env ends up readable by its owner only.
"""

import getpass
import os
import sys
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"NACKSEC1"
HEADER_LEN = len(MAGIC) + 3 + 16 + 12


def open_sealed(blob: bytes, passphrase: str) -> bytes:
    if not blob.startswith(MAGIC) or len(blob) < HEADER_LEN + 16:
        raise ValueError("not a NACK sealed file")
    n_log2, r, p = blob[8], blob[9], blob[10]
    salt, nonce = blob[11:27], blob[27:39]
    header, body = blob[:HEADER_LEN], blob[HEADER_LEN:]
    key = Scrypt(salt=salt, length=32, n=2**n_log2, r=r, p=p).derive(passphrase.encode())
    return AESGCM(key).decrypt(nonce, body, header)


def parse(text: str) -> dict[str, str]:
    pairs = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            pairs[k.strip()] = v.strip()
    return pairs


def merge(env_path: Path, new: dict[str, str]) -> None:
    lines = env_path.read_text().splitlines() if env_path.exists() else []
    done = set()
    for i, line in enumerate(lines):
        k = (
            line.split("=", 1)[0].strip()
            if "=" in line and not line.lstrip().startswith("#")
            else None
        )
        if k in new:
            lines[i] = f"{k}={new[k]}"
            done.add(k)
    lines += [f"{k}={v}" for k, v in new.items() if k not in done]
    env_path.write_text("\n".join(lines) + "\n")
    os.chmod(env_path, 0o600)


def main() -> None:
    args = sys.argv[1:]
    env_path = Path(".env")
    if "--env" in args:
        i = args.index("--env")
        env_path = Path(args[i + 1])
        del args[i : i + 2]
    if len(args) != 1:
        sys.exit("usage: uv run tools/secrets_open.py <file.env.enc> [--env .env]")
    passphrase = os.environ.get("NACK_SECRET_PASSPHRASE") or getpass.getpass("Passphrase: ")
    try:
        pairs = parse(open_sealed(Path(args[0]).read_bytes(), passphrase).decode())
    except InvalidTag:
        sys.exit("Wrong passphrase, or the file was changed. Nothing was written.")
    merge(env_path, pairs)
    print(f"Wrote {len(pairs)} keys into {env_path} (values not shown): {', '.join(pairs)}")


if __name__ == "__main__":
    main()
