# Variant A Plan: Doc-Extracted Computed Fixtures

> **Parent:** `proposal/compatibility-manifest` (EP 1 baseline)  
> **Scope:** Advisory compatibility manifest only; no changes to normative
> negotiation, profiles, or `source/schemas/`. Version stamps in implementer
> profiles remain the implementer's decision.

## Strategy

Reuse the repository's existing annotated-example machinery
(`scripts/validate_examples.py`) as the fixture generator. Every ```` ```json ````
block in `docs/**/*.md` is already bound to a schema, op, and direction via
`<!-- ucp:example schema=... [op=...] [direction=...] [target=...] -->`.

For each of the two snapshots (`D-1` and `D`):

1. Extract annotated JSON blocks from that snapshot's `docs/` tree, skipping
   `skip` annotations and malformed blocks.
2. Reduce each block to canonical JSON (`reduce_to_canonical_json`), apply
   `extract` / `target` and merge with that snapshot's `scripts/scaffolds/`
   exactly as `process_block()` does.
3. Read the capability name from the resolved schema (`name`, e.g.
   `dev.ucp.shopping.checkout`). Write each payload and a `.meta.json` sidecar
   (`capability`, `schema`, `op`, `direction`, `actor`,
   `authored_at: base|head`, `description` with source file:line) into a
   generated fixtures directory.
4. Cap fixtures per `(capability, op, direction)` to keep cross-validation
   bounded; prefer smallest and structurally distinct payloads.
5. Feed the generated directory to the existing
   `scripts/compatibility_manifest.py --fixtures <dir>` to produce the 2x2
   directional matrix. No changes to the manifest generator and no
   vertical-specific pipeline at this stage; targeted manifest generation is
   deferred.

`D-1` is already in production and `D` is validated in CI, so generated
payloads are not filtered by a separate self-validation gate at this stage.

## Why PR #1224 works naturally here

PR #1224 edits the bare `incomplete` documentation examples as part of the
change. Thus `D-1` docs contribute a bare `incomplete` Business response while
`D` docs contribute an `incomplete` + `messages[]` response - both sides of
the directional matrix emerge from documentation with zero hand-written
fixtures.

## Implementation tasks

- [ ] `scripts/generate_fixtures_doc_extracted.py` (stdlib only, imports
      `validate_examples.py` helpers): `--base-dir`, `--head-dir`, `--out`,
      `--max-per-direction`, `--ucp-schema`.
- [ ] Emit deterministic fixture names and metadata; skip elision-sentinel
      leftovers by reusing `strip_ellipsis()`.
- [ ] Wire generation into `.github/workflows/compatibility.yml` and
      `.github/workflows/dispatch-sdk-sync.yml` as a temporary step, or run
      locally for the benchmark.
- [ ] Regression check with simulated #1224: checkout `request` =
      `compatible`, checkout `response` = `breaking_for_old_sender`.

## Limitations

- **Coverage:** Variant A does *not* synthesize for changed constraints; it
  relies on documentation coverage. If a changed constraint is undocumented,
  Variant A will under-report. This is the main trade-off to measure against
  Variants B and C.
- Elided (`...`) and `target=`-only examples need scaffold merging to yield
  complete payloads; some blocks may remain unrecoverable and must be skipped
  with a reason.
- Other in-repo payload sources (`scripts/scaffolds/*.json`,
  `reference/transcripts/*.md`) are available as additional witnesses if doc
  coverage proves insufficient, without changing the pipeline.

## Evaluation criteria

| Metric | Target |
| --- | --- |
| #1224 checkout response classification | `breaking_for_old_sender`, `upgrade_first: [business]` |
| #1224 checkout request classification | `compatible` |
| Fixtures generated (base / head) | Count, dedupe ratio, scaffold-merge success rate |
| Runtime | Wall time for extraction + cross-validation on both snapshots |
| False negatives | Changed constraints with no extracted witness (compare with Variant C) |
