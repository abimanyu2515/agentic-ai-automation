"""Encrypt the vault's project logins again with VAULT_ENCRYPTION_KEY. Run it once,
with the app stopped, after setting VAULT_ENCRYPTION_KEY in .env:

    python -m backend.scripts.rekey_vault --dry-run
    python -m backend.scripts.rekey_vault

Each value encrypted with the old key from the git history is decrypted and
encrypted again with the new key. A value the new key already reads is left as
it is, so running it twice changes nothing. When any value can be read by
neither key, the file is not changed at all. Prints counts only, never a value.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from backend.services import vault_service
from backend.utils.crypto import decrypt_value, encrypt_value, legacy_key, vault_key


def rekey(vault_path: Path, dry_run: bool = False) -> dict[str, int]:
    """Returns counts: `rekeyed`, `already_new`, `unreadable`. Writes the file
    only when something was re-keyed, nothing is unreadable, and not dry_run."""
    new_key = vault_key()  # RuntimeError when VAULT_ENCRYPTION_KEY is missing or unsafe
    old_key = legacy_key()
    counts = {"rekeyed": 0, "already_new": 0, "unreadable": 0}
    if not vault_path.exists():
        return counts
    vault = json.loads(vault_path.read_text(encoding="utf-8") or "{}")

    for entry in vault.values():
        for field, enc in entry.items():
            if not field.endswith("_enc") or not enc:
                continue
            if decrypt_value(enc, new_key) is not None:
                counts["already_new"] += 1
                continue
            plain = decrypt_value(enc, old_key)
            if plain is None:
                counts["unreadable"] += 1
                continue
            entry[field] = encrypt_value(plain, new_key)
            counts["rekeyed"] += 1

    if counts["rekeyed"] and not counts["unreadable"] and not dry_run:
        _replace(vault_path, json.dumps(vault, indent=2))
    return counts


def _replace(path: Path, text: str) -> None:
    """Write next to the file, then swap, so a crash never leaves half a vault."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".vault-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--vault", type=Path, default=None, help="vault file (default: backend/database/vault.json)")
    parser.add_argument("--dry-run", action="store_true", help="count what would change, write nothing")
    args = parser.parse_args(argv)

    try:
        counts = rekey(args.vault or vault_service.VAULT_PATH, dry_run=args.dry_run)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 2
    print(
        f"Re-keyed {counts['rekeyed']} values, {counts['already_new']} already used the new key, "
        f"{counts['unreadable']} unreadable."
    )
    if counts["unreadable"]:
        print("Nothing was written: some values match neither key.", file=sys.stderr)
        return 1
    if args.dry_run and counts["rekeyed"]:
        print("Dry run: nothing was written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
