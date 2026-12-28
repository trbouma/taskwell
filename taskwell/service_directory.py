"""Read-only Clear402 service discovery. Never select a payment destination."""
import re

OPERATIONS = {"Text": "metered", "Coding": "metered-coding"}


def services(info):
    if (not isinstance(info, dict) or info.get("name") != "Clear402"
            or type(info.get("discovery_version")) is not int or info["discovery_version"] != 1
            or not isinstance(info.get("services"), dict)):
        raise ValueError("Unsupported Clear402 directory")
    return info["services"]


def catalogue(entry, operation):
    # Only root-relative model catalogues. No authorities, traversal, encodings,
    # fragments or arbitrary queries. Never follow a directory's POST target.
    if not isinstance(entry, dict):
        raise ValueError
    path = entry.get("catalogue")
    if (not isinstance(path, str) or len(path) > 256
            or not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*models(?:[?]operation=[a-z-]+)?", path)
            or ("?" in path and path.split("?")[1] != "operation=" + operation)):
        raise ValueError
    return path


def fixed(info):
    directory = services(info)
    chat = directory.get("chat")
    endpoints = chat.get("endpoints") if isinstance(chat, dict) else None
    if not isinstance(endpoints, list) or not any(
        isinstance(e, dict) and e.get("method") == "GET" and e.get("path") == "/api/terms"
        for e in endpoints
    ):
        raise ValueError
    return catalogue(directory.get("fixed"), "fixed"), "/api/terms"


def metered(info):
    directory = services(info)
    paths = {}
    for label, key in OPERATIONS.items():
        if key in directory:
            try:
                paths[label] = catalogue(directory[key], key)
            except ValueError:
                paths[label] = None  # Invalid link, distinct from an absent service.
    return paths
