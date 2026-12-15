"""Product-owned binding for the template's existing synthetic example."""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import REPO_ROOT
from .services.contracts import (
    ArtifactPointer, CasePointer, ContentLimits, SchemaBinding, require,
)


@dataclass(frozen=True)
class ExampleContentContract:
    limits: ContentLimits = field(default_factory=ContentLimits)
    schemas: dict = field(default_factory=lambda: {
        role: SchemaBinding(REPO_ROOT / "docs/contracts/schemas" / (name + ".schema.json"), component)
        for role, name, component in (
            ("index", "case-index", "CaseIndex"), ("manifest", "case-manifest", "CaseManifest"),
            ("artifact", "trace", "Trace"), ("readiness", "readiness", "Readiness"),
        )
    })

    def cases(self, index: dict) -> tuple[CasePointer, ...]:
        return tuple(CasePointer(row["case_id"], row["manifest_path"]) for row in index["cases"])

    def artifacts(self, manifest: dict) -> tuple[ArtifactPointer, ...]:
        artifact = manifest["artifact"]
        return (ArtifactPointer(artifact["path"], declared_bytes=int(artifact["bytes"])),)

    def validate_index(self, index: dict) -> None:
        ids = [row["case_id"] for row in index["cases"]]
        require(index["n_cases"] == len(ids) and index["default_case"] in ids and ids == sorted(ids))

    def validate_manifest(self, index: dict, pointer: CasePointer, manifest: dict) -> None:
        require(manifest["case_id"] == pointer.case_id)
        require(manifest["engine"]["version"] == index["engine_version"])
        require(manifest["lane"] == manifest["gate"]["lane"])

    def validate_artifact(self, pointer: ArtifactPointer, manifest: dict, artifact: dict) -> None:
        require(artifact["case_id"] == manifest["case_id"])
        require(artifact["schema"] == manifest["artifact"]["trace_schema"])
        require(len({len(artifact[key]) for key in ("t", "S", "I", "R")}) == 1)

    def validate_readiness(self, readiness: dict) -> None:
        ids = [row["id"] for row in readiness["contracts"]]
        require(len(ids) == len(set(ids)))
        # No availability overlay or invented digest: structural providers retain
        # their explicitly authored provenance and the producer owns readiness.


def default_contract() -> ExampleContentContract:
    return ExampleContentContract()
