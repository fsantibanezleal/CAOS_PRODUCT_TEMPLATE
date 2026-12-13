"""Synchronize structural-provider versions/digest without upgrading its states.

This is a labelled fixture metadata stamp, never production readiness computation.
The existing pure readiness producer remains responsible for the actual bake.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.exceptions import NoSuchResource

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app.services.contracts import (  # noqa: E402
    MAX_DOCUMENT_BYTES, Unavailable, decode_json, regular_ancestors,
)
from check_contracts import parse_catalog  # noqa: E402

FIXTURE = ROOT / "docs/contracts/fixtures/data/derived/readiness.json"
CATALOG = ROOT / "docs/contracts/catalog.md"
SCHEMA = ROOT / "docs/contracts/schemas/readiness.schema.json"
METADATA_BYTES = 1024 * 1024


def read_bounded(path: Path, limit: int = METADATA_BYTES) -> bytes:
    if regular_ancestors(path, directory=False).st_size > limit:
        raise ValueError("Metadata exceeds its byte bound")
    with path.open("rb") as source:
        raw = source.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Metadata exceeds its byte bound")
    return raw


def _deny(uri):
    raise NoSuchResource(ref=uri)


def stamp_document(catalog: Path, source: dict) -> dict:
    schema = decode_json(read_bounded(SCHEMA, MAX_DOCUMENT_BYTES))
    validator = Draft202012Validator(schema, registry=Registry(retrieve=_deny))
    if next(validator.iter_errors(source), None) is not None:
        raise ValueError("Source fixture violates the readiness schema")
    raw = read_bounded(catalog).replace(b"\r\n", b"\n")
    parsed = parse_catalog(raw.decode("utf-8"))
    if parsed is None:
        raise ValueError("A complete contract catalog is required")
    _header, rows = parsed
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)) or "readiness" not in ids or "api" not in ids:
        raise ValueError("Catalog identities are inconsistent")
    bound = [row for row in rows if row["id"] != "readiness"]
    if [entry["id"] for entry in source["contracts"]] != [row["id"] for row in bound]:
        raise ValueError("Fixture identities/order must match the catalog without its readiness self-row")
    document = deepcopy(source)
    for entry, row in zip(document["contracts"], bound, strict=True):
        if entry["id"] == "api":
            if (entry["state"], entry["status"], entry["provenance"], entry["missing"]) != ("missing", "real", None, []):
                raise ValueError("The structural fixture cannot promote dormant API availability")
        elif (entry["state"], entry["status"], entry["provenance"], entry["missing"]) != (
                "provider", "active", row["provider"].split(":", 1)[0], []):
            raise ValueError("A structural provider fixture must retain its declared provider states")
        entry["version"] = row["version"]
    document["catalog_sha256"] = hashlib.sha256(raw).hexdigest()
    if next(validator.iter_errors(document), None) is not None:
        raise ValueError("Stamped fixture violates the readiness schema")
    return document


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--source", type=Path, default=FIXTURE)
    parser.add_argument("--output", type=Path, default=FIXTURE)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    try:
        document = stamp_document(args.catalog, decode_json(read_bounded(args.source)))
        if args.check:
            try:
                current = decode_json(read_bounded(args.output))
            except (OSError, ValueError, Unavailable):
                current = None
            if current != document:
                print("provider-readiness: not current; run python scripts/stamp_provider_readiness.py")
                return 1
            print("provider-readiness: current (structural fixture; no state upgrade)")
            return 0
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        print("provider-readiness: stamped versions/digest; authored states preserved")
        return 0
    except (OSError, ValueError, Unavailable) as exc:
        print("provider-readiness: refused (" + str(exc) + ")")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
