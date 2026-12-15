"""Export/check actual dormant-app metadata and its documentary source bindings.

This starts no server and performs no scientific work. Source digests provide
currency/provenance; --check independently compares the current actual app.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "docs/contracts"
sys.path.insert(0, str(ROOT))

from app.main import create_app  # noqa: E402
from app.services.contracts import (  # noqa: E402
    MAX_DOCUMENT_BYTES, ConfigurationError, Unavailable, decode_json, regular_ancestors,
)


def source_manifest(registry, contracts_root: Path = CONTRACTS) -> list[dict]:
    """Only actual admitted bindings; no guessed titles, paths or repaired hashes."""
    rows, components, paths = [], set(), set()
    root = Path(contracts_root).absolute()
    for role, binding in sorted(registry.bindings.items()):
        path = binding.path.absolute()
        relative = path.relative_to(root).as_posix()
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", relative)
                or any(part in (".", "..") for part in relative.split("/"))
                or not relative.endswith(".schema.json")):
            raise ValueError("Source binding must be a safe relative contract schema path")
        identity = relative.casefold()
        if binding.component in components or identity in paths:
            raise ValueError("Aliased source bindings cannot be exported")
        components.add(binding.component)
        paths.add(identity)
        regular_ancestors(path, directory=False)
        with path.open("rb") as source:
            raw = source.read(MAX_DOCUMENT_BYTES + 1)
        if decode_json(raw) != registry.schema(role):
            raise ValueError("Source schema changed after app construction")
        rows.append({"role": role, "component": binding.component, "path": relative,
                     "sha256": hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()})
    return rows


def export_document() -> dict:
    app = create_app()
    document = deepcopy(app.openapi())
    document["x-caos-source-schemas"] = source_manifest(app.state.content_store.registry)
    return document


def check_document(path: Path):
    info = regular_ancestors(path, directory=False)
    if info.st_size > MAX_DOCUMENT_BYTES:
        raise Unavailable("bounds")
    with path.open("rb") as source:
        raw = source.read(MAX_DOCUMENT_BYTES + 1)
    return decode_json(raw)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=CONTRACTS / "api.openapi.json")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    try:
        actual = export_document()
        if args.check:
            try:
                current = check_document(args.output)
            except (OSError, Unavailable):
                current = None
            if current != actual:
                print("openapi: not current; run python scripts/export_dormant_openapi.py")
                return 1
            print("openapi: current (actual app and source bindings)")
            return 0
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(actual, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("openapi: wrote actual app metadata and source bindings")
        return 0
    except (OSError, ValueError, ConfigurationError, Unavailable) as exc:
        print("openapi: refused (" + str(exc) + ")")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
