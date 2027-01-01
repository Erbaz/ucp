# Compatibility manifest (minimal baseline)

Decision-support prototype for per-capability compatibility and SDK versioning
([#1300](https://github.com/Universal-Commerce-Protocol/ucp/discussions/1300)).
See [PLAN.MD](../PLAN.MD) for the EP roadmap and computed-fixture variants.

## What the minimal layer does

`scripts/compatibility_manifest.py` compares two `source/schemas/` snapshots:

1. Computes the transitive relative `$ref` closure for every `dev.ucp.*`
   capability and tracks composing extensions via `$defs`.
2. Reports directly changed and indirectly affected capabilities.
3. Accepts computed fixtures (`--fixtures`) when provided and cross-validates
   them against both snapshots via `ucp-schema validate`.
4. Emits `compatibility-manifest.json` and a Markdown step summary rendered
   by `scripts/render_compatibility_summary.py` from
   `scripts/templates/compatibility_summary.md.tmpl` (stdlib `string.Template`;
   actor-oriented views with no version or profile advice).

## Running locally

```sh
python3 scripts/compatibility_manifest.py \
  --base-schemas <old>/source/schemas \
  --head-schemas source/schemas \
  --base-version 2026-08-25 --head-version draft \
  --base-commit <sha> --head-commit <sha> \
  --out compatibility-manifest.json --summary-out summary.md
```
