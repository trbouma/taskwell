"""Dedicated Mainstay service identity. No user keys or wallet dependencies."""

import hashlib
import ipaddress
import json
import os
from contextlib import closing

from bech32 import bech32_decode, bech32_encode, convertbits
from coincurve import PrivateKey


def encode_key(prefix, raw):
    return bech32_encode(prefix, convertbits(raw, 8, 5))


def decode_key(prefix, value):
    hrp, words = bech32_decode(value)
    if hrp != prefix or not words:
        raise ValueError("Invalid key")
    raw = convertbits(words, 5, 8, False)
    if not raw or len(raw) != 32:
        raise ValueError("Invalid key")
    return bytes(raw)


class Identity:
    def __init__(self, vault, initialize=False):
        path = vault.path.with_name("service.nsec")
        self.npub = None
        with closing(vault.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            bound = None
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='service_identity'"
            ).fetchone():
                bound = db.execute(
                    "SELECT npub FROM service_identity WHERE id=1"
                ).fetchone()
            if initialize:
                if bound:
                    raise RuntimeError("Service identity already bound")
                secret = encode_key("nsec", PrivateKey().secret)
                with os.fdopen(
                    os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
                ) as f:
                    f.write(secret + "\n")
                    f.flush()
                    os.fsync(f.fileno())
            if not path.exists() and not bound:
                return
            if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
                raise RuntimeError(
                    "Restore the private Taskwell service key with mode 0600"
                )
            try:
                secret = path.read_text().strip()
                if not secret.startswith("nsec1"):
                    raise ValueError
                public = PrivateKey(decode_key("nsec", secret)).public_key.format()[1:]
            except Exception:
                raise RuntimeError("Invalid Taskwell service key") from None
            self.npub = encode_key("npub", public)
            self.fips = str(ipaddress.IPv6Address(bytes([0xFD]) + hashlib.sha256(public).digest()[:15]))
            if bound and bound[0] != self.npub:
                raise RuntimeError("Taskwell service identity mismatch")
            if not bound:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS service_identity (id INTEGER PRIMARY KEY CHECK(id=1), npub TEXT NOT NULL)"
                )
                db.execute("INSERT INTO service_identity VALUES(1,?)", (self.npub,))

    def public(self):
        return dict(
            npub=self.npub,
            fips_ipv6_address=self.fips,
            type="taskwell",
            management="independent",
            state="uncommissioned",
            descriptor_event_id=None,
            operator=None,
        )


if __name__ == "__main__":
    import sys

    from vault import Vault

    if sys.argv[1:] not in (["init"], ["info"]):
        raise SystemExit("Use identity.py init or info")
    identity = Identity(Vault(), initialize=sys.argv[1] == "init")
    print(json.dumps(identity.public() if identity.npub else {"state": "unconfigured"}))
