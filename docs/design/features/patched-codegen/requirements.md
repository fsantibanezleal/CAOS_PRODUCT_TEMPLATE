# Patched contract-generation dependency

R-PCG-001 THE generator SHALL use minimatch 11.0.10 while retaining the audited Redocly original and adapted source hashes.
Gate: frontend/scripts/codegen-compatibility.test.mjs

R-PCG-002 IF the superseded minimatch 11.0.1 is installed, THEN THE generator SHALL refuse before changing vendor source.
Gate: frontend/scripts/codegen-compatibility.test.mjs

R-PCG-003 THE compatibility preparation SHALL preserve its refusal of unexpected dependency versions, modified vendor bytes and shared or linked writable files.
Gate: frontend/scripts/codegen-compatibility.test.mjs
