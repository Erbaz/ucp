# EP Plan: Per-Capability Compatibility & SDK Versioning

> **Discussion:** [#1300](https://github.com/Universal-Commerce-Protocol/ucp/discussions/1300)  
> **Scope (EP 1 — Advisory Decision Support):** Automatically compute per-capability, directional compatibility (`D-1` → `D`) in CI and emit `compatibility-manifest.json` so SDKs and implementers know which capabilities remain compatible across versions—with **zero** manual PR declarations or hand-written fixtures, and **zero** changes to UCP's normative negotiation rules. *(Automatic SDK version stamping / profile helpers can follow in a subsequent EP.)*

---

## 1. Minimal Baseline (This Commit)

This branch establishes the clean starting layer:
- **Schema closure & diffing** ([scripts/compatibility_manifest.py](scripts/compatibility_manifest.py)): Computes transitive relative `$ref` closures per `dev.ucp.*` capability (plus `$defs` composing extensions) and identifies direct vs. indirect changes.
- **Validation runner:** Runs `ucp-schema validate` across `D-1` and `D` snapshots when computed fixtures are supplied.
- **CI integration:**
  - [.github/workflows/compatibility.yml](.github/workflows/compatibility.yml): Runs manifest generation on schema PRs.
  - [.github/workflows/dispatch-sdk-sync.yml](.github/workflows/dispatch-sdk-sync.yml): Generates the manifest (non-blocking) against the previous `release/*` branch and attaches `compatibility_manifest` to the `ucp-schemas-updated` dispatch.

---

## 2. Primary Test Case: PR #1224

PR #1224 (`status: "incomplete"` in `dev.ucp.shopping.checkout` requiring an actionable reason) is our baseline validation target. The manifest stamps the exact compared pair in `from` (`version: D-1`, `commit: <sha>`) and `to` (`version: D`, `commit: <sha>`); every result below is a pairwise finding about `D-1` → `D`, not a claim about other versions or about which version stamps an implementer should set:
- **`request`:** Unchanged → `compatible` for the `D-1` → `D` pair.
- **`response`:**
  - `D-1` bare `incomplete` payload × `D` schema → **FAIL** (`breaking_for_old_sender`).
  - `D` `incomplete` + `messages[]` payload × `D-1` schema → **PASS**.
- **Expected manifest outcome:** `dev.ucp.shopping.checkout` reports `compatible` for `request` and `breaking_for_old_sender` for `response`, with upgrade guidance that a `D` Business can still serve a `D-1` Platform while a `D` Platform cannot accept a bare `incomplete` from a `D-1` Business. Unchanged capabilities report `compatible` for the `D-1` → `D` pair. Version stamps in implementer profiles (`supported_versions`, `version`) remain the implementer's decision and are not emitted by this EP.

---

## 3. Logical Pipeline Architecture

```mermaid
flowchart LR
  S["D-1 & D Schemas"] --> R["1. $ref Closure & Diff"]
  R -->|"Changed capabilities only"| G["2. Computed Fixture Generator"]
  G -->|"Minimal branch payloads"| V["3. ucp-schema Cross-Validator"]
  V -->|"2x2 directional matrix"| C["4. Version Convergence"]
  C --> M["compatibility-manifest.json"]
  M --> SDK["5. SDK Sync Workflows"]
```

1. **`$ref` Closure & Diff:** Prunes unchanged capabilities immediately; catches indirect impacts from shared `common/types/*` edits.
2. **Computed Fixture Generator:** Mechanically produces minimal valid payloads per diffed schema branch (`required`, `enum`, `if/then`, `anyOf`, `minLength`)—no manual PR fixtures.
   - **Invariant 1 (Self-validation):** Every generated `D-1` payload must pass `D-1`, and every `D` payload must pass `D`, before measuring cross-version breaks.
   - **Invariant 2 (Diff-driven targeting):** Generation must target the changed constraints (e.g., `if status == "incomplete"`), not generic minimal payloads.
3. **Cross-Validator (`ucp-schema validate`):** Evaluates `D-1` payloads against `D` schemas and `D` payloads against `D-1` schemas per `(capability, op, direction)`.
4. **Advisory Compatibility Manifest (`compatibility-manifest.json`):** Reports per-capability compatibility status (`compatible`, `breaking_for_old_sender`, `breaking_for_new_sender`, `incompatible_both_directions`) and upgrade-order guidance.
   - **PR Gate (`compatibility.yml`):** Fails if a changed capability has no generated witness, or if a breaking direction is detected without a breaking-change notice.
   - **SDK Sync (`dispatch-sdk-sync.yml`):** Non-blocking; attaches `compatibility_manifest` to `ucp-schemas-updated` so SDKs can bundle it locally inside the package (e.g., `src/ucp_sdk/compatibility-manifest.json` alongside `openapi.json` and `ucp-lock.json`) for offline inspection and programmatic checks, plus surface migration notes in the sync PR—while leaving profile `version` / `supported_versions` decisions to the implementer.

---

## 4. Variant Branches to Test

We will branch from this minimal baseline to prototype and benchmark three computed-fixture strategies against PR #1224 and other schema changes:

| Branch / Variant | Strategy | What to Evaluate |
| :--- | :--- | :--- |
| **Variant A** (`doc-extracted`) | Extract `<!-- ucp:example -->` blocks from `docs/` via `scripts/validate_examples.py` and cross-validate. | Zero generation code, but only covers documented scenarios. |
| **Variant B** (`schema-synthesized`) | Walk resolved `D-1` & `D` schemas to synthesize minimal valid payloads per `enum` / `oneOf` / `if-then` branch. | Full branch coverage without docs, watch for combinatorial blowup. |
| **Variant C** (`diff-scoped-hybrid`) | Diff resolved `D-1` vs `D` schemas first to isolate changed paths/branches, then synthesize/extract **only** for those paths. | Speed + precision; avoids generating payloads for untouched subtrees. |
