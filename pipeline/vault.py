"""Encrypt the stored history and the page's data with the page passphrase.

The repository and the page are public but the prices are licensed for personal
use, so nothing readable is ever committed or published. AES-256-GCM, with the
key derived by PBKDF2. site/app.js does the same decryption in the browser.

  python -m pipeline.vault open STORE   unpack the stored history, if there is one
  python -m pipeline.vault save STORE   pack the history
  python -m pipeline.vault archive DIR  encrypt the new review files, one file for each, to add to the archive branch
  python -m pipeline.vault publish      write the encrypted files that the page loads
"""
import functools
import gzip
import json
import os
import sys
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .common import ROOT, SITE_DATA, SITE_HISTORY, read_json

ITERATIONS = 600_000
MIN_LENGTH = 12


@functools.lru_cache
def _key(passphrase: str, salt: bytes) -> AESGCM:
    return AESGCM(PBKDF2HMAC(SHA256(), 32, salt, ITERATIONS).derive(passphrase.encode()))


def encrypt(data: bytes, passphrase: str, salt: bytes | None = None) -> bytes:
    """Files that share a salt share a key, so the browser derives it only once."""
    salt, nonce = salt or os.urandom(16), os.urandom(12)
    return salt + nonce + _key(passphrase, salt).encrypt(nonce, gzip.compress(data), None)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    """Raises InvalidTag when the passphrase is wrong."""
    return gzip.decompress(_key(passphrase, blob[:16]).decrypt(blob[16:28], blob[28:], None))


def open_store(blob: bytes, passphrase: str, old: str) -> bytes:
    """Try the current passphrase, then the previous one. The next save uses the current one."""
    try:
        return decrypt(blob, passphrase)
    except InvalidTag:
        if not old:
            sys.exit("PAGE_PASSPHRASE has changed. Add the previous one as a PAGE_PASSPHRASE_OLD secret and run again.")
    try:
        data = decrypt(blob, old)
    except InvalidTag:
        sys.exit("Neither PAGE_PASSPHRASE nor PAGE_PASSPHRASE_OLD opens the stored history.")
    print("Passphrase change: opened with the old one, and saving with the new one.")
    return data


def stored_files() -> list[Path]:
    return sorted([*(ROOT / "data/prices").glob("*.csv"), *(ROOT / "data/summaries").glob("*.json"), *(ROOT / "data").glob("history.json"), *(ROOT / "data").glob("early.json"), *(ROOT / "data").glob("releases.json"),
                   *(ROOT / "data/volumes").glob("*.csv"), *(ROOT / "data").glob("macro.json"), *(ROOT / "data/portfolio").glob("*.*"),
                   *(ROOT / "data/archive").glob("*.json")])  # archive files wait here only if they could not be added to the archive branch


def main() -> None:
    passphrase = os.environ["PAGE_PASSPHRASE"].strip()
    if len(passphrase) < MIN_LENGTH:
        sys.exit(f"PAGE_PASSPHRASE needs at least {MIN_LENGTH} characters.")
    command = sys.argv[1]
    if command == "publish":
        salt = os.urandom(16)
        bundle = {name: read_json(SITE_DATA / f"{name}.json") for name in ("screener", "news", "summary", "releases", "macro", "ideas")}
        (SITE_DATA / "bundle.enc").write_bytes(encrypt(json.dumps(bundle).encode(), passphrase, salt))
        for name in bundle:
            (SITE_DATA / f"{name}.json").unlink(missing_ok=True)
        for path in SITE_HISTORY.glob("*.json"):
            path.with_suffix(".enc").write_bytes(encrypt(path.read_bytes(), passphrase, salt))
            path.unlink()
        return
    store = Path(sys.argv[2])
    if command == "archive":
        for path in sorted((ROOT / "data/archive").glob("*.json")):
            store.mkdir(parents=True, exist_ok=True)
            # The same layout as the store, so that "open" unpacks either.
            (store / f"{path.stem}.enc").write_bytes(encrypt(json.dumps({str(path.relative_to(ROOT)): path.read_text()}).encode(), passphrase))
        return
    if command == "save":
        files = {str(path.relative_to(ROOT)): path.read_text() for path in stored_files()}
        news = SITE_DATA / "news.json"
        if news.exists():
            files["site/data/news.json"] = news.read_text()
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_bytes(encrypt(json.dumps(files).encode(), passphrase))
    elif command == "open" and store.exists():
        for name, text in json.loads(open_store(store.read_bytes(), passphrase, os.environ.get("PAGE_PASSPHRASE_OLD", "").strip())).items():
            path = ROOT / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)


if __name__ == "__main__":
    main()
