"""Bounded, root-bound delivery of explicitly indexed JSON documents."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat

from .contracts import (
    ArtifactPointer, CasePointer, ConfigurationError, ContentContract, ContentLimits,
    Document, NotFound, SchemaRegistry, Unavailable, decode_json, require,
    regular_ancestors,
)

INDEX = "manifests/index.json"
READINESS = "readiness.json"


def portable_path(name: str, maximum: int = 512, *, case_id: bool = False) -> str:
    if type(name) is not str or not 0 < len(name) <= maximum:
        raise NotFound("path")
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)*", name):
        raise NotFound("path")
    if case_id and "/" in name or not case_id and not name.endswith(".json"):
        raise NotFound("path")
    for part in name.split("/"):
        if part.endswith(".") or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part, re.I):
            raise NotFound("path")
    return name


def _regular(path: Path, *, directory: bool):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise Unavailable("path")
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise Unavailable("path")
    return info


def _identity(info):
    # Windows lstat and fstat can expose different historical ctime meanings.
    # Cross-interface identity uses fields with the same meaning on both; each
    # interface's ctime is still checked against its own before/after value.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, getattr(info, "st_birthtime_ns", None)


def _cleanup_preserving_primary(action, descriptor: int, primary: BaseException) -> None:
    try:
        action()
    except BaseException as secondary:
        primary.cleanup_errors = (*getattr(primary, "cleanup_errors", ()), secondary)
        primary.cleanup_descriptor = descriptor
        BaseException.add_note(primary, "Content descriptor cleanup also failed: " + type(secondary).__name__)


class ContentStore:
    def __init__(self, root: Path, contract: ContentContract) -> None:
        callbacks = ("cases", "artifacts", "validate_index", "validate_manifest", "validate_artifact", "validate_readiness")
        if (not isinstance(contract, ContentContract) or not isinstance(contract.limits, ContentLimits)
                or not all(callable(getattr(contract, name, None)) for name in callbacks)):
            raise ConfigurationError("A complete content-contract adapter is required")
        self.root = Path(root).absolute()
        self.contract = contract
        self.limits = contract.limits
        self.registry = SchemaRegistry(contract.schemas)

    def _path(self, relative: str) -> tuple[Path, object]:
        try:
            portable_path(relative, self.limits.path_chars)
        except NotFound as exc:
            raise Unavailable("path") from exc
        current = self.root
        regular_ancestors(current, directory=True)
        parts = relative.split("/")
        for index, part in enumerate(parts):
            current = current / part
            info = _regular(current, directory=index < len(parts) - 1)
        if not current.resolve().is_relative_to(self.root.resolve()):
            raise Unavailable("path")
        return current, info

    def _read(self, relative: str, role: str, limit: int, *, integrity: ArtifactPointer | None = None) -> Document:
        try:
            path, named_before = self._path(relative)
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(path, flags)
            try:
                stream = os.fdopen(descriptor, "rb")
            except BaseException as primary:
                _cleanup_preserving_primary(lambda: os.close(descriptor), descriptor, primary)
                raise
            try:
                opened = os.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode) or _identity(opened) != _identity(named_before):
                    raise Unavailable("changed")
                if opened.st_size > limit:
                    raise Unavailable("bounds")
                raw = stream.read(limit + 1)
                closed = os.fstat(stream.fileno())
                _, named_after = self._path(relative)
                if (_identity(opened) != _identity(closed) or _identity(opened) != _identity(named_after)
                        or opened.st_ctime_ns != closed.st_ctime_ns
                        or named_before.st_ctime_ns != named_after.st_ctime_ns
                        or len(raw) != opened.st_size):
                    raise Unavailable("changed")
            except BaseException as primary:
                _cleanup_preserving_primary(stream.close, descriptor, primary)
                raise
            else:
                try:
                    stream.close()
                except BaseException as primary:
                    primary.cleanup_descriptor = descriptor
                    raise
            if len(raw) > limit:
                raise Unavailable("bounds")
        except OSError as exc:
            failure = Unavailable("missing" if isinstance(exc, FileNotFoundError) else "io")
            failure.cleanup_errors = getattr(exc, "cleanup_errors", ())
            failure.cleanup_descriptor = getattr(exc, "cleanup_descriptor", None)
            raise failure from exc
        if integrity is not None:
            require(integrity.declared_bytes is None or len(raw) == integrity.declared_bytes, "integrity")
            require(integrity.sha256 is None or hashlib.sha256(raw).hexdigest() == integrity.sha256, "integrity")
        value = decode_json(raw, depth=self.limits.depth)
        self.registry.validate(role, value)
        return Document(relative, raw, value)

    def _cases(self, index: Document) -> tuple[CasePointer, ...]:
        self.contract.validate_index(index.value)
        pointers = self.contract.cases(index.value)
        require(type(pointers) is tuple and 0 < len(pointers) <= self.limits.cases, "inventory")
        ids, paths = set(), set()
        for pointer in pointers:
            require(type(pointer) is CasePointer, "inventory")
            try:
                portable_path(pointer.case_id, self.limits.path_chars, case_id=True)
                portable_path(pointer.manifest_path, self.limits.path_chars)
            except NotFound as exc:
                raise Unavailable("inventory") from exc
            require(pointer.manifest_path.casefold() not in (INDEX, READINESS), "inventory")
            identity, path = pointer.case_id.casefold(), pointer.manifest_path.casefold()
            require(identity not in ids and path not in paths, "inventory")
            ids.add(identity)
            paths.add(path)
        return pointers

    def index(self) -> Document:
        result = self._read(INDEX, "index", self.limits.index_bytes)
        self._cases(result)
        return result

    def _manifest(self, index: Document, pointer: CasePointer, limit: int | None = None) -> Document:
        result = self._read(pointer.manifest_path, "manifest", self.limits.manifest_bytes if limit is None else limit)
        self.contract.validate_manifest(index.value, pointer, result.value)
        return result

    def manifest(self, case_id: str) -> Document:
        portable_path(case_id, self.limits.path_chars, case_id=True)
        index = self.index()
        pointer = next((p for p in self._cases(index) if p.case_id == case_id), None)
        if pointer is None:
            raise NotFound("case")
        return self._manifest(index, pointer)

    def _artifacts(self, manifest: Document) -> tuple[ArtifactPointer, ...]:
        pointers = self.contract.artifacts(manifest.value)
        require(type(pointers) is tuple and 0 < len(pointers) <= self.limits.declarations, "inventory")
        seen = set()
        for pointer in pointers:
            require(type(pointer) is ArtifactPointer, "inventory")
            try:
                portable_path(pointer.path, self.limits.path_chars)
            except NotFound as exc:
                raise Unavailable("inventory") from exc
            require(pointer.path.casefold() not in (INDEX, READINESS)
                    and not pointer.path.casefold().startswith("manifests/"), "inventory")
            require(pointer.path.casefold() not in seen, "inventory")
            seen.add(pointer.path.casefold())
            if pointer.schema_key not in self.registry.bindings:
                raise ConfigurationError("Unknown declared artifact schema")
            require(pointer.declared_bytes is None or type(pointer.declared_bytes) is int
                    and 0 < pointer.declared_bytes <= self.limits.artifact_bytes, "integrity")
            require(pointer.sha256 is None or type(pointer.sha256) is str
                    and re.fullmatch(r"[a-f0-9]{64}", pointer.sha256) is not None, "integrity")
        return pointers

    def artifact(self, relative: str) -> Document:
        portable_path(relative, self.limits.path_chars)
        if relative.casefold() in (INDEX, READINESS) or relative.casefold().startswith("manifests/"):
            raise NotFound("artifact")
        index = self.index()
        cases = self._cases(index)
        if relative.casefold() in {p.manifest_path.casefold() for p in cases}:
            raise NotFound("artifact")
        inventory, count, seen, selected = 0, 0, set(), None
        for case in cases:
            remaining = self.limits.inventory_bytes - inventory
            if remaining <= 0:
                raise Unavailable("inventory")
            try:
                manifest = self._manifest(index, case, min(self.limits.manifest_bytes, remaining))
                inventory += len(manifest.raw)
                pointers = self._artifacts(manifest)
            except Unavailable as exc:
                raise Unavailable("inventory") from exc
            count += len(pointers)
            require(count <= self.limits.declarations, "inventory")
            for pointer in pointers:
                identity = pointer.path.casefold()
                require(identity not in seen, "inventory")
                seen.add(identity)
                if pointer.path == relative:
                    selected = pointer, manifest
        if selected is None:
            raise NotFound("artifact")
        pointer, manifest = selected
        result = self._read(relative, pointer.schema_key, self.limits.artifact_bytes, integrity=pointer)
        if pointer.schema_key != "artifact":
            self.registry.validate("artifact", result.value)
        self.contract.validate_artifact(pointer, manifest.value, result.value)
        return result

    def readiness(self) -> Document:
        result = self._read(READINESS, "readiness", self.limits.readiness_bytes)
        self.contract.validate_readiness(result.value)
        return result
