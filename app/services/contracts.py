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
import stat
from types import MappingProxyType
from typing import Protocol, runtime_checkable
from urllib.parse import quote, urldefrag, urljoin

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
from referencing.jsonschema import DRAFT202012

MAX_INTEGER = 9007199254740991
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
ROLES = frozenset(("index", "manifest", "artifact", "readiness"))
DIALECT = "https://json-schema.org/draft/2020-12/schema"


class ConfigurationError(ValueError):
    """An invalid trusted adapter/schema prevents app construction."""


class ContentFailure(Exception):
    """Only a safe category crosses the HTTP boundary, never exception text."""

    def __init__(self, code: str = "invalid") -> None:
        super().__init__(code)
        self.code = code
        self.cleanup_errors: tuple[BaseException, ...] = ()
        self.cleanup_descriptor: int | None = None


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


def regular_ancestors(path: Path, *, directory: bool):
    """Check every absolute ancestor before following any configured path."""
    absolute = path.absolute()
    ancestors = [*reversed(absolute.parents), absolute]
    for index, member in enumerate(ancestors):
        info = member.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise Unavailable("path")
        is_directory = index < len(ancestors) - 1 or directory
        if not (stat.S_ISDIR(info.st_mode) if is_directory else stat.S_ISREG(info.st_mode)):
            raise Unavailable("path")
    return info


def _scalar(text: str) -> None:
    try:
        text.encode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise Unavailable("json") from exc


def validate_json_domain(value: object, *, depth: int = 128) -> None:
    """Exact JSON values; traversal storage grows with depth, not width."""
    active: set[int] = set()

    def visit(node, level):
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
            try:
                if type(node) is dict:
                    for key, child in node.items():
                        if type(key) is not str:
                            raise Unavailable("json")
                        _scalar(key)
                        visit(child, level + 1)
                else:
                    for child in node:
                        visit(child, level + 1)
            finally:
                active.remove(id(node))

    visit(value, 0)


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


def _check_dialect(schema) -> None:
    if isinstance(schema, dict) and schema.get("$schema", DIALECT) not in (DIALECT, DIALECT + "#"):
        raise ConfigurationError("Only the JSON Schema2020-12 dialect is supported")


def _effective_schema(resource) -> dict:
    """Refine actual integer schema nodes without moving original locations."""
    nodes = set()

    def mark(member):
        if isinstance(member.contents, dict):
            nodes.add(id(member.contents))
        for child in member.subresources():
            mark(child)

    mark(resource)

    def derive(node):
        if isinstance(node, list):
            return [derive(child) for child in node]
        if not isinstance(node, dict):
            return node
        result = {key: derive(value) for key, value in node.items()}
        if id(node) in nodes:
            types = node.get("type", ())
            types = (types,) if isinstance(types, str) else types
            if "integer" in types and "number" not in types:
                result.setdefault("allOf", []).append({"minimum": -MAX_INTEGER, "maximum": MAX_INTEGER})
        return result

    return derive(resource.contents)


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
        self._resources = {}
        resources = {}
        components = {}

        def register(uri, resource):
            if uri in resources and resources[uri].contents != resource.contents:
                raise ConfigurationError("Conflicting schema identity")
            resources[uri] = resource

        try:
            for key, binding in self.bindings.items():
                if type(key) is not str or not isinstance(binding, SchemaBinding):
                    raise ConfigurationError("Invalid schema binding")
                path = binding.path.absolute()
                regular_ancestors(path, directory=False)
                with path.open("rb") as source:
                    raw = source.read(MAX_DOCUMENT_BYTES + 1)
                schema = decode_json(raw)
                if type(schema) is not dict:
                    raise ConfigurationError("Schema must be an object")
                _check_dialect(schema)
                Draft202012Validator.check_schema(schema)
                if binding.component in components and components[binding.component] != schema:
                    raise ConfigurationError("Conflicting schema component")
                components[binding.component] = schema
                folder = hashlib.sha256(str(path.parent).encode("utf-8")).hexdigest()
                uri = "https://contracts.invalid/" + folder + "/" + path.name
                resource = Resource.from_contents(schema, default_specification=DRAFT202012)
                register(uri, resource)
                if "$id" in schema:
                    register(urljoin(uri, schema["$id"]), resource)
                self._schemas[key], self._uris[key] = schema, uri
                self._resources[key] = resource

            def register_children(resource, base):
                _check_dialect(resource.contents)
                identity = resource.id()
                base = urljoin(base, identity) if identity is not None else base
                if identity is not None:
                    register(base, resource)
                for child in resource.subresources():
                    register_children(child, base)

            for key, resource in self._resources.items():
                register_children(resource, self._uris[key])
            registry = Registry(retrieve=_deny_retrieval).with_resources(resources.items())
            self._registry = registry
            self._validators = {}

            def verify_references(resource, base):
                identity = resource.id()
                base = urljoin(base, identity) if identity is not None else base
                node = resource.contents
                if isinstance(node, dict):
                    for keyword in ("$ref", "$dynamicRef"):
                        if keyword in node:
                            registry.resolver(base).lookup(node[keyword])
                for child in resource.subresources():
                    verify_references(child, base)

            for key, resource in self._resources.items():
                verify_references(resource, self._uris[key])

            # Original contents determine identity admission before any policy
            # refinement. Keep their source views, then build a separate local
            # effective graph for both validation and exported metadata.
            self._effective_schemas = {key: _effective_schema(resource) for key, resource in self._resources.items()}
            self._resources = {key: Resource.from_contents(schema, default_specification=DRAFT202012)
                               for key, schema in self._effective_schemas.items()}
            resources = {}
            for key, resource in self._resources.items():
                register(self._uris[key], resource)
                register_children(resource, self._uris[key])
            registry = Registry(retrieve=_deny_retrieval).with_resources(resources.items())
            self._registry = registry
            for key, resource in self._resources.items():
                identity = resource.id()
                entry_uri = urljoin(self._uris[key], identity) if identity is not None else self._uris[key]
                self._validators[key] = Draft202012Validator(
                    {"$ref": entry_uri}, registry=registry, format_checker=FormatChecker(),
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

    def openapi_components(self) -> dict:
        """Embed local resources without changing their reference semantics."""
        locations, schema_nodes, resources = {}, {}, []

        def locate(node, pointer):
            if isinstance(node, dict):
                locations[id(node)] = pointer
            if isinstance(node, dict):
                for key, child in node.items():
                    locate(child, pointer + "/" + key.replace("~", "~0").replace("/", "~1"))
            elif isinstance(node, list):
                for index, child in enumerate(node):
                    locate(child, pointer + "/" + str(index))

        def mark(resource, base, scope, component, *, root=False):
            original_base = base
            identity = resource.id()
            if identity is not None:
                base = urljoin(base, identity)
            if root or identity is not None:
                pointer = locations[id(resource.contents)]
                virtual = "https://contracts.invalid/runtime-schema/" + component
                if not root:
                    virtual += "/resource/" + quote(pointer, safe="")
                aliases = {base, original_base} if root else {base}
                scope = len(resources)
                resources.append((virtual, aliases))
            if isinstance(resource.contents, dict):
                schema_nodes[id(resource.contents)] = base, scope, root or identity is not None
            for child in resource.subresources():
                mark(child, base, scope, component)

        ordered = sorted(self._resources, key=lambda key: (self.bindings[key].component, key))
        for key in ordered:
            resource = self._resources[key]
            locate(resource.contents, "")
            mark(resource, self._uris[key], None, self.bindings[key].component, root=True)

        # Identical registered aliases denote one resource, even when two roles
        # embed it. Choose its public identity deterministically, never by path.
        parents = list(range(len(resources)))

        def representative(index):
            while parents[index] != index:
                parents[index] = parents[parents[index]]
                index = parents[index]
            return index

        aliases = {}
        for index, (_virtual, names) in enumerate(resources):
            for name in names:
                if name in aliases:
                    parents[representative(index)] = representative(aliases[name])
                aliases[name] = index
        identities = {}
        for index, (virtual, _names) in enumerate(resources):
            group = representative(index)
            identities[group] = min(virtual, identities.get(group, virtual))
        virtual_by_scope = {index: identities[representative(index)] for index in range(len(resources))}
        virtual_by_alias = {name: virtual_by_scope[index] for name, index in aliases.items()}

        def render(node):
            if isinstance(node, list):
                return [render(value) for value in node]
            if not isinstance(node, dict):
                return node
            schema = schema_nodes.get(id(node))
            result = {}
            if schema is not None:
                base, scope, is_resource = schema
                if is_resource:
                    result["$id"] = virtual_by_scope[scope]
            for name, value in node.items():
                if schema is not None and name == "$id":
                    continue
                if schema is not None and name in ("$ref", "$dynamicRef"):
                    if value.startswith("#"):
                        target, fragment = base, value[1:]
                    else:
                        target, fragment = urldefrag(urljoin(base, value))
                    result[name] = virtual_by_alias[target] + ("#" + fragment if fragment else "")
                else:
                    result[name] = render(value)
            return result

        return {self.bindings[key].component: render(schema)
                for key, schema in self._effective_schemas.items()}
