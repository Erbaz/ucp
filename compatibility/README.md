# Compatibility manifest (prototype)

Decision-support prototype discussed in
[#1300](https://github.com/Universal-Commerce-Protocol/ucp/discussions/1300).
It does not change negotiation, profiles, or schemas.

## What it does

`scripts/compatibility_manifest.py` compares two `source/schemas/` snapshots:

1. For every `dev.ucp.*` capability, it computes the transitive relative `$ref`
   closure of the capability's entry schema (so a change to a shared schema such
   as `common/types/message.json` registers on the capabilities that use it).
2. It reports directly changed capabilities, indirectly affected capabilities,
   and composing extensions.
3. For each capability with fixtures, it validates each frozen fixture against
   both snapshots using `ucp-schema validate`, producing the directional matrix:
   old payload × new schema, and new payload × old schema.
4. It checks `declarations.json` (`--strict`) and emits
   `compatibility-manifest.json` plus a Markdown summary for implementers.

## Fixtures

`fixtures/<capability>/<case>.json` plus `<case>.meta.json`:

- payloads are immutable specimens of what a sender emitted under a version;
- `meta.json` declares `capability`, `schema`, `op`, `direction`, `actor`, and
  `authored_at` (`base` or `head`), plus an optional `description`;
- never edit an old fixture to make it pass a new schema - add a new fixture
  instead. Editing an old fixture destroys the measurement.

## Running locally

```sh
ucp-schema --version   # 2.2.0
python3 scripts/compatibility_manifest.py \
  --base-schemas <old>/source/schemas \
  --head-schemas source/schemas \
  --base-version 2026-08-25 --head-version draft \
  --base-commit <sha> --head-commit <sha> \
  --out compatibility-manifest.json --summary-out summary.md --strict
```

## CI integration

- `.github/workflows/compatibility.yml`: runs on PRs touching schemas, fixtures,
  or declarations; fails `--strict` if a directly changed capability has no
  declaration or the fixtures contradict it.
- `.github/workflows/dispatch-sdk-sync.yml`: generates the manifest before
  dispatching `ucp-schemas-updated` to `python-sdk` and `js-sdk`, uploads it as
  the `compatibility-manifest` artifact, prints implementer guidance as step
  notices, and includes `compatibility_manifest` in the dispatch payload.
  `workflow_dispatch` supports `dry_run: true` for testing in a fork without
  App secrets.

## Limitations

Fixtures prove declared payloads' behavior under both snapshots; they cannot
prove that no possible payload breaks. Implementers still declare the versions
they actually support.
