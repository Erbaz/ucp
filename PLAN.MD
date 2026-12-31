# Variant A Plan: SDK-Scoped In-Repo Witness Extraction

> **Parent:** `proposal/compatibility-manifest` (EP 1 baseline)  
> **Scope:** Advisory compatibility manifest only; no changes to normative
> negotiation, profiles, or `source/schemas/`. Version stamps in implementer
> profiles remain the implementer's decision.

## Authoritative scope (derived from the SDK pipeline)

`python-sdk/scripts/generate_models.py` builds every model from:

```
ucp-schema generate-openapi --schema-dir <ucp>/source/schemas --vertical shopping
datamodel-code-generator --input openapi.json --output src/ucp_sdk/models/schemas/_generated.py
```

with the vertical recorded in `ucp-lock.json` (`"vertical": "shopping"`).
That `source/schemas` tree + `--vertical shopping` closure is the authoritative
set of schemas that impact the SDK. Variant A derives its in-scope schema set
from that exact input path (the vertical's schemas plus their reachable
`common/**`, `transports/**`, and root schemas), rather than treating all JSON
in the repository equally.

The SDK pipeline consumes *schemas*, not payloads, so it defines the **scope**
of the evaluation. The payload witnesses used for cross-validation come from
the in-repo artifacts that CI already validates against those same schemas:

1. **`scripts/scaffolds/*.json`** (primary): 39 canonical complete payloads
   named `<schema_path_underscored>_<direction>_<op>.json`, a direct 1:1 map
   to `source/schemas/**/*.json`. PR #1224 updates these scaffolds as part of
   the contract change.
2. **`docs/**/*.md` annotated examples**: extracted via
   `scripts/validate_examples.py` helpers, filtered strictly to
   `<!-- ucp:example schema=... -->` paths that resolve inside the in-scope
   `source/schemas` set, and merged with the matching scaffold from (1).
3. **`reference/transcripts/*.md`**: real REST/MCP request and response
   payloads from the reference implementation that CI runs against the
   same schemas; parsed as an additional witness source.

All three are part of Variant A's extraction, not optional follow-ups.

## Strategy

For each of the two snapshots (`D-1` and `D`):

1. Determine the in-scope schema set from that snapshot's `source/schemas`
   using the same `--vertical shopping` compilation path as the SDK.
2. Extract witnesses from the three sources above. For `docs/` blocks,
   reduce to canonical JSON (`reduce_to_canonical_json`), apply `extract` /
   `target` and merge with that snapshot's `scripts/scaffolds/` exactly as
   `process_block()` does.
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

`D-1` is already in production and `D` is validated in CI, so witnesses are
not filtered by a separate self-validation gate at this stage.

## Why PR #1224 works naturally here

PR #1224 updates the `shopping_checkout_response.json` scaffold and the bare
`incomplete` documentation examples as part of the change. Thus `D-1`
contributes a bare `incomplete` Business response while `D` contributes an
`incomplete` + `messages[]` response - both sides of the directional matrix
emerge from the same artifacts CI uses, with zero hand-written fixtures.

## Implementation tasks

- [ ] `scripts/generate_fixtures_sdk_scoped.py` (stdlib only, imports
      `validate_examples.py` helpers): `--base-dir`, `--head-dir`, `--out`,
      `--max-per-direction`, `--ucp-schema`.
- [ ] Derive in-scope schema paths from `source/schemas` + `--vertical shopping`
      (the same input as `generate-openapi`) without adding a flag to
      `compatibility_manifest.py`.
- [ ] Extract from scaffolds, annotated doc examples, and reference
      transcripts; emit deterministic fixture names and metadata, reusing
      `strip_ellipsis()` for elision sentinels.
- [ ] Wire generation into `.github/workflows/compatibility.yml` and
      `.github/workflows/dispatch-sdk-sync.yml` as a step, or run locally for
      the benchmark.
- [ ] Regression check with simulated #1224: checkout `request` =
      `compatible`, checkout `response` = `breaking_for_old_sender`.

## Limitations

- **Coverage:** Variant A does *not* synthesize for changed constraints; it
  relies on the in-repo witness corpus. If a changed constraint has no witness
  in scaffolds, docs, or transcripts, Variant A will under-report. This is the
  main trade-off to measure against Variants B and C.
- Elided (`...`) and `target=`-only examples need scaffold merging to yield
  complete payloads; some blocks may remain unrecoverable and must be skipped
  with a reason.
- Scopes to the `shopping` vertical that `python-sdk` compiles today; other
  verticals can be added when SDKs compile them without changing the pipeline.

## Evaluation criteria

| Metric | Target |
| --- | --- |
| #1224 checkout response classification | `breaking_for_old_sender`, `upgrade_first: [business]` |
| #1224 checkout request classification | `compatible` |
| Fixtures generated (base / head) | Count by source, dedupe ratio, scaffold-merge success rate |
| Runtime | Wall time for extraction + cross-validation on both snapshots |
| False negatives | Changed constraints with no extracted witness (compare with Variant C) |
