"""Lossless OakGate sharing for Clear credits. Validate proofs after unwrapping."""
import base64
import re

import bech32

PREFIX = "cashub1"
MAX_STANDARD = 8192
MAX_SHARED = len(PREFIX) + 7 + ((MAX_STANDARD - 6) * 6 + 4) // 5
BECH32M = 0x2BC830A3


def _checksum(words):
    return bech32.bech32_polymod(bech32.bech32_hrp_expand("cashub") + words) ^ BECH32M


def standard(value):
    """Keep existing cashuB bytes, including optional padding, for payment recovery."""
    if not isinstance(value, str) or len(value) > MAX_SHARED:
        raise ValueError("Invalid token length")
    if value.startswith("cashuB") and len(value) <= MAX_STANDARD:
        return value
    if (not value.startswith((PREFIX, PREFIX.upper())) or not value.isascii()
            or not (value.isupper() or value.islower())):
        raise ValueError("Invalid sharing format")
    try:
        words = [bech32.CHARSET.index(c) for c in value[len(PREFIX):].lower()]
    except ValueError:
        raise ValueError("Invalid sharing alphabet") from None
    if len(words) <= 7 or words[0] > 2 or _checksum(words):
        raise ValueError("Invalid sharing checksum")
    raw = bech32.convertbits(words[1:-6], 5, 8, pad=False)
    if not raw or words[0] not in (0, -len(raw) % 3):
        raise ValueError("Invalid sharing padding")
    data = base64.urlsafe_b64encode(bytes(raw)).decode().rstrip("=") + "=" * words[0]
    if len(data) + 6 > MAX_STANDARD:
        raise ValueError("Invalid token length")
    return "cashuB" + data


def shared(token):
    """Return Bech32m for a validated envelope, falling back to the original on legacy data."""
    if len(token) > MAX_STANDARD or not re.fullmatch(r"cashuB[A-Za-z0-9_-]+={0,2}", token):
        return token
    data = token[6:]
    bare = data.rstrip("=")
    try:
        raw = base64.urlsafe_b64decode(bare + "=" * (-len(bare) % 4))
    except ValueError:
        return token
    canonical = base64.urlsafe_b64encode(raw).decode()
    if data not in (canonical, canonical.rstrip("=")):
        return token
    words = [len(data) - len(bare)] + bech32.convertbits(raw, 8, 5)
    checksum = _checksum(words + [0] * 6)
    words.extend((checksum >> shift) & 31 for shift in range(25, -1, -5))
    return PREFIX + "".join(bech32.CHARSET[word] for word in words)
