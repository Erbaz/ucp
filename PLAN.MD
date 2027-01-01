# Variant A Plan: In-Repo Witness Extraction

> **Parent:** `proposal/compatibility-manifest` (EP 1 baseline; see its
> black-box contract in `PLAN.MD` there).  
> **Scope:** Advisory compatibility manifest only; no changes to normative
> negotiation, profiles, or `source/schemas/`.

## Interface (invariable across all variants)

```
evaluate(D-1 root, D root) -> compatibility-manifest.json
```

Same inputs, same manifest schema, same CI wiring as Variants B and C. Only the
internal witness strategy below differs. The SDK-side companion
(`Erbaz/python-sdk` branch `feat/compatibility-manifest`, which bundles the
manifest into the sync PR) is shared unchanged by all variants; see the baseline
`PLAN.MD` on `proposal/compatibility-manifest`.

## Internal strategy

1. Derive the SDK-relevant capability scope identically for each root from
   `<root>/source/schemas` compiled with `--vertical shopping` (the exact input
   to `ucp-schema generate-openapi` in `python-sdk/scripts/generate_models.py`).
2. Extract witnesses **from inside each snapshot root** (no external inputs):
   - `<root>/scripts/scaffolds/*.json` - canonical payloads keyed 1:1 to
     `source/schemas` paths (`<schema>_<direction>_<op>.json`);
   - `<root>/docs/**/*.md` annotated `<!-- ucp:example -->` blocks - reduced
     via `validate_examples.py` helpers, filtered to in-scope schemas, and
     merged with the matching scaffold;
   - `<root>/reference/transcripts/*.md` - real REST/MCP request/response
     payloads from the reference implementation.
3. Assign `(capability, schema, op, direction, actor, authored_at: base|head,
   description)` metadata; dedupe and cap witnesses per
   `(capability, op, direction)` to keep cross-validation bounded.
4. Hand the generated witnesses to the shared cross-validator and manifest
   writer (`scripts/compatibility_manifest.py --fixtures <dir>`), which
   produces the identical 2x2 matrix and `compatibility-manifest.json`.

`D-1` is already in production and `D` is validated in CI, so no separate
self-validation gate is applied. Targeted / diff-scoped manifest generation
remains deferred.

## Implementation tasks

- [ ] `scripts/generate_fixtures_sdk_scoped.py` (stdlib only, imports
      `validate_examples.py` helpers): `--base-dir`, `--head-dir`, `--out`,
      `--max-per-direction`, `--ucp-schema`.
- [ ] Derive in-scope schema paths from `<root>/source/schemas` +
      `--vertical shopping` without adding a flag to
      `compatibility_manifest.py`.
- [ ] Extract from scaffolds, annotated doc examples, and reference
      transcripts; emit deterministic names/metadata, reusing `strip_ellipsis()`
      for elision sentinels.
- [ ] Wire into the existing workflows for benchmarking (same invocation
      shape as Variants B and C).
- [ ] Regression check with simulated #1224: checkout `request` =
      `compatible`, checkout `response` = `breaking_for_old_sender`.

## Limitations

- Does not synthesize for changed constraints; can only detect breaks for
  constraints exercised by in-repo witnesses. Changed constraints with no
  witness are reported as uncovered, not as `compatible`.
- Elided (`...`) and `target=`-only examples need scaffold merging; some blocks
  may be unrecoverable and must be skipped with a reason.

## Evaluation criteria

| Metric | Target |
| --- | --- |
| #1224 checkout response classification | `breaking_for_old_sender`, `upgrade_first: [business]` |
| #1224 checkout request classification | `compatible` |
| Witnesses generated | Count by source, dedupe ratio, scaffold-merge success rate |
| Runtime | Wall time for extraction + cross-validation |
| Coverage / false negatives | Changed constraints with no witness (compare with B and C) |
