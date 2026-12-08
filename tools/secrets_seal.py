# /// script
# requires-python = ">=3.12"
# dependencies = ["cryptography>=43"]
# ///
"""Encrypt a small KEY=VALUE env file so it can be sent to a teammate.

Lead only. Usage (from the repo root):

    uv run tools/secrets_seal.py <plain.env> <out.env.enc>

The passphrase comes from NACK_SECRET_PASSPHRASE if set; otherwise a strong random one is generated
and printed once. Send the .enc file and the passphrase through two different channels. Never commit
either. Format: scrypt (n=2^17, r=8, p=1) derives a 256-bit key; AES-256-GCM encrypts, with the
header authenticated as associated data.
"""

import os
import secrets
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"NACKSEC1"
N_LOG2, R, P = 17, 8, 1


def derive_key(passphrase: str, salt: bytes, n_log2: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**n_log2, r=r, p=p).derive(passphrase.encode())


def seal(plain: bytes, passphrase: str) -> bytes:
    salt, nonce = os.urandom(16), os.urandom(12)
    header = MAGIC + bytes([N_LOG2, R, P]) + salt + nonce
    key = derive_key(passphrase, salt, N_LOG2, R, P)
    return header + AESGCM(key).encrypt(nonce, plain, header)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("usage: uv run tools/secrets_seal.py <plain.env> <out.env.enc>")
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    plain = src.read_bytes()
    keys = [
        ln.split("=", 1)[0].strip()
        for ln in plain.decode().splitlines()
        if "=" in ln and not ln.lstrip().startswith("#")
    ]
    if not keys:
        sys.exit(f"{src}: no KEY=VALUE lines found")
    passphrase = os.environ.get("NACK_SECRET_PASSPHRASE")
    generated = passphrase is None
    if generated:
        passphrase = secrets.token_urlsafe(18)  # 24 characters, about 144 bits
    out.write_bytes(seal(plain, passphrase))
    os.chmod(out, 0o600)
    print(f"Sealed {len(keys)} keys ({', '.join(keys)}) into {out}")
    if generated:
        print(f"Passphrase (shown once; send it separately from the file): {passphrase}")


if __name__ == "__main__":
    main()
