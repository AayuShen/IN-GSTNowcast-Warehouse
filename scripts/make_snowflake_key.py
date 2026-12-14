r"""Make a key pair for signing in to Snowflake from scripts (no password, works with MFA accounts).

    .venv\Scripts\python.exe scripts\make_snowflake_key.py

Writes the private key OUTSIDE this repo (default: %USERPROFILE%\.snowflake\gst_rsa_key.p8),
encrypted with a passphrase you type, and prints the one SQL line to run in Snowsight.
Never commit or share the .p8 file or its passphrase.
"""
from __future__ import annotations

import argparse
import getpass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def make_key(out: Path, passphrase: str) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.BestAvailableEncryption(passphrase.encode()),
        )
    )
    public_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    # Snowflake wants the key body only, without the BEGIN/END lines.
    return "".join(line for line in public_pem.splitlines() if "-----" not in line)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(Path.home() / ".snowflake" / "gst_rsa_key.p8"))
    args = parser.parse_args()
    out = Path(args.out)
    if out.exists():
        raise SystemExit(f"{out} already exists. Delete it first if you really want a new key.")
    passphrase = getpass.getpass("Choose a passphrase for the key (you will put it in .env): ")
    if len(passphrase) < 8:
        raise SystemExit("Use at least 8 characters.")
    body = make_key(out, passphrase)
    print(f"\nPrivate key written to {out}")
    print("\nRun this in a Snowsight worksheet (replace YOUR_USER with your Snowflake user name):\n")
    print(f"alter user YOUR_USER set rsa_public_key='{body}';\n")
    print("Then in .env set:")
    print(f"  SNOWFLAKE_PRIVATE_KEY_FILE={out}")
    print("  SNOWFLAKE_PRIVATE_KEY_PASSPHRASE=<the passphrase you just chose>")


if __name__ == "__main__":
    main()
