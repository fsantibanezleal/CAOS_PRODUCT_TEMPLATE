"""Local content contracts and strict JSON admission; no scientific imports."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, fields
import hashlib
import json
import math
from pathlib import Path
import re
from types import MappingProxyType
from typing import Protocol, runtime_checkable
from urllib.parse import urljoin

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.validators import extend
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
from referencing.jsonschema import DRAFT202012

MAX_INTEGER = 9007199254740991
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
ROLES = frozenset(("index", "manifest", "artifact", "readiness"))


class ConfigurationError(ValueError):
    """An invalid trusted adapter/schema prevents app construction."""


class ContentFailure(Exception):
    """Only a safe category crosses the HTTP boundary, never exception text."""

    def __init__(self, code: str = "invalid") -> None:
        super().__init__(code)
        self.code = code


class Unavailable(ContentFailure):
    """Declared data cannot currently be delivered."""


class NotFound(ContentFailure):
    """A request has no safe, unambiguous declared member."""


class ContractViolation(Unavailable):
    """A trusted adapter explicitly reports a data-semantic violation."""


@dataclass(frozen=True)
class SchemaBinding:
    path: Path
    component: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "path", Path(self.path))
        if type(self.component) is not str or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.component):
            raise ConfigurationError("Invalid schema component")


@dataclass(frozen=True)
class CasePointer:
    case_id: str
    manifest_path: str


@dataclass(frozen=True)
class ArtifactPointer:
    path: str
    schema_key: str = "artifact"
    declared_bytes: int | None = None
    sha256: str | None = None


@dataclass(frozen=True)
class ContentLimits:
    index_bytes: int = 1024 * 1024
    readiness_bytes: int = 1024 * 1024
    manifest_bytes: int = 64 * 1024
    artifact_bytes: int = MAX_DOCUMENT_BYTES
    inventory_bytes: int = 16 * 1024 * 1024
    cases: int = 1024
    declarations: int = 4096
    path_chars: int = 512
    depth: int = 128

    def __post_init__(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            if type(value) is not int or not 0 < value <= item.default:
                raise ConfigurationError("Content limits must be positive and may only be stricter")


@dataclass(frozen=True)
class Document:
    relative_path: str
    raw: bytes
    value: object


@runtime_checkable
class ContentContract(Protocol):
    schemas: Mapping[str, SchemaBinding]
    limits: ContentLimits

    def cases(self, index: dict) -> tuple[CasePointer, ...]: ...
    def artifacts(self, manifest: dict) -> tuple[ArtifactPointer, ...]: ...
    def validate_index(self, index: dict) -> None: ...
    def validate_manifest(self, index: dict, pointer: CasePointer, manifest: dict) -> None: ...
    def validate_artifact(self, pointer: ArtifactPointer, manifest: dict, artifact: dict) -> None: ...
    def validate_readiness(self, readiness: dict) -> None: ...


def require(condition: bool, code: str = "invalid") -> None:
    if not condition:
        raise ContractViolation(code)


def _scalar(text: str) -> None:
    try:
        text.encode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise Unavailable("json") from exc


def validate_json_domain(value: object, *, depth: int = 128) -> None:
    """Exact builtin JSON values, finite numbers and Unicode scalar strings."""
    active: set[int] = set()
    stack = [(value, 0, False)]
    while stack:
        node, level, leaving = stack.pop()
        if leaving:
            active.remove(id(node))
            continue
        if level > depth or type(node) not in (dict, list, str, int, float, bool, type(None)):
            raise Unavailable("json")
        if type(node) is str:
            _scalar(node)
        elif type(node) is int and abs(node) > MAX_INTEGER:
            raise Unavailable("json")
        elif type(node) is float and not math.isfinite(node):
            raise Unavailable("json")
        elif type(node) in (dict, list):
            if id(node) in active:
                raise Unavailable("json")
            active.add(id(node))
            stack.append((node, level, True))
            if type(node) is dict:
                for key, child in node.items():
                    if type(key) is not str:
                        raise Unavailable("json")
                    _scalar(key)
                    stack.append((child, level + 1, False))
            else:
                stack.extend((child, level + 1, False) for child in node)


def _integer(token: str) -> int:
    if len(token.lstrip("-")) > 16:
        raise Unavailable("json")
    value = int(token)
    if abs(value) > MAX_INTEGER:
        raise Unavailable("json")
    return value


def _floating(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise Unavailable("json")
    return value


def _constant(_token: str):
    raise Unavailable("json")


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise Unavailable("json")
        result[key] = value
    return result


def decode_json(raw: bytes, *, depth: int = 128) -> object:
    if type(raw) is not bytes or len(raw) > MAX_DOCUMENT_BYTES or raw.startswith(b"\xef\xbb\xbf"):
        raise Unavailable("json")
    try:
        value = json.loads(raw.decode("utf-8", errors="strict"), parse_int=_integer,
                           parse_float=_floating, parse_constant=_constant, object_pairs_hook=_pairs)
        validate_json_domain(value, depth=depth)
        return value
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        raise Unavailable("json") from exc


def _safe_integer(_checker, value) -> bool:
    if type(value) is int:
        return abs(value) <= MAX_INTEGER
    return type(value) is float and math.isfinite(value) and value.is_integer() and abs(value) <= MAX_INTEGER


SafeValidator = extend(Draft202012Validator, type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", _safe_integer))


def _deny_retrieval(uri: str):
    raise NoSuchResource(ref=uri)


class SchemaRegistry:
    """Only explicitly bound local files resolve; no network/file retrieval."""

    def __init__(self, bindings: Mapping[str, SchemaBinding]) -> None:
        if not isinstance(bindings, Mapping) or not ROLES <= set(bindings):
            raise ConfigurationError("All four document schema roles are required")
        self.bindings = MappingProxyType(dict(bindings))
        self._schemas = {}
        self._uris = {}
        resources = {}
        components = {}
        try:
            for key, binding in self.bindings.items():
                if type(key) is not str or not isinstance(binding, SchemaBinding):
                    raise ConfigurationError("Invalid schema binding")
                path = binding.path.absolute()
                if path.is_symlink() or not path.is_file():
                    raise ConfigurationError("Schema must be a local regular file")
                with path.open("rb") as source:
                    raw = source.read(MAX_DOCUMENT_BYTES + 1)
                schema = decode_json(raw)
                if type(schema) is not dict:
                    raise ConfigurationError("Schema must be an object")
                Draft202012Validator.check_schema(schema)
                if binding.component in components and components[binding.component] != schema:
                    raise ConfigurationError("Conflicting schema component")
                components[binding.component] = schema
                folder = hashlib.sha256(str(path.parent).encode("utf-8")).hexdigest()
                uri = "https://contracts.invalid/" + folder + "/" + path.name
                resource = Resource.from_contents(schema, default_specification=DRAFT202012)
                resources[uri] = resource
                if "$id" in schema:
                    resources[urljoin(uri, schema["$id"])] = resource
                self._schemas[key], self._uris[key] = schema, uri
            registry = Registry(retrieve=_deny_retrieval).with_resources(resources.items())
            self._validators = {}
            for key, schema in self._schemas.items():
                resolver = registry.resolver(self._uris[key])
                stack = [schema]
                while stack:
                    node = stack.pop()
                    if isinstance(node, dict):
                        if "$ref" in node:
                            resolver.lookup(node["$ref"])
                        stack.extend(node.values())
                    elif isinstance(node, list):
                        stack.extend(node)
                self._validators[key] = SafeValidator(
                    {"$ref": self._uris[key]}, registry=registry, format_checker=FormatChecker(),
                )
        except ConfigurationError:
            raise
        except Exception as exc:
            raise ConfigurationError("Invalid local schema configuration") from exc

    def validate(self, key: str, value: object) -> None:
        if key not in self._validators:
            raise ConfigurationError("Unknown artifact schema binding")
        validate_json_domain(value)
        if next(self._validators[key].iter_errors(value), None) is not None:
            raise Unavailable("schema")

    def schema(self, key: str) -> dict:
        return deepcopy(self._schemas[key])
