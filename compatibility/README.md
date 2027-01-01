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

## CI integration (Erbaz fork)

- `.github/workflows/compatibility.yml`: runs on PRs to `main`, `release/**`,
  `variant-*`, and `proposal/*`; uploads the `compatibility-manifest` artifact
  and actor-oriented step summary.
- `.github/workflows/dispatch-sdk-sync.yml`: runs on `push` to `main` and
  `release/**` (when `source/schemas/**` changes), on `create` of a
  `release/*` branch, and on manual `workflow_dispatch`. It resolves the pushed
  branch name and 40-char commit SHA, generates the compatibility manifest,
  uploads it as the `compatibility-manifest` artifact, and dispatches
  `ucp-schemas-updated` with `compatibility_manifest` in `client_payload` to
  `Erbaz/python-sdk` only. `workflow_dispatch` supports `dry_run: true` to
  generate the manifest without dispatching.

Required repository secrets in `Erbaz/ucp` for the dispatch step:

- `APP_ID` and `APP_PRIVATE_KEY` for a GitHub App installed on
  `Erbaz/python-sdk` with **Contents: read and write** and repository dispatch
  access. Without these secrets the manifest is still generated and uploaded,
  but no dispatch is sent.

The SDK workflow (`Erbaz/python-sdk/.github/workflows/sync-models.yml`) handles
`ucp-schemas-updated` by pushing a sync branch and creating/updating a PR into
`main` (or the corresponding release branch); it does not push generated files
directly to `main`.
