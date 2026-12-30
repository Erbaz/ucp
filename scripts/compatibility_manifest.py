#!/usr/bin/env python3
#   Copyright 2026 UCP Authors
#
#   Licensed under the Apache License, Version 2.0 (the "License");
#   you may not use this file except in compliance with the License.
#   You may obtain a copy of the License at
#
#       http://www.apache.org/licenses/LICENSE-2.0
#
#   Unless required by applicable law or agreed to in writing, software
#   distributed under the License is distributed on an "AS IS" BASIS,
#   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#   See the License for the specific language governing permissions and
#   limitations under the License.

"""Generate a per-capability compatibility manifest for two schema snapshots.

The manifest is prototype decision support for SDK releases: it says which
capabilities actually changed, in which wire direction, and how to stage an
upgrade. It does not change negotiation or prove that any application's
handlers conform.

Two inputs are compared:

  * `--base-schemas`: an older `source/schemas/` tree (e.g. a release/D branch);
  * `--head-schemas`: the candidate `source/schemas/` tree.

For every capability whose `$ref` closure (including shared schemas) differs,
frozen fixtures from `--fixtures` are validated against both snapshots using
`ucp-schema validate`. The four results per fixture give the directional
matrix: old payload x new schema, and new payload x old schema.

Optionally `--declarations` carries the PR's declared classification; `--strict`
fails when an affected capability has no declaration or the fixtures contradict
it. `--summary-out` writes a Markdown summary suitable for $GITHUB_STEP_SUMMARY.

No third-party Python dependencies; requires the `ucp-schema` binary on PATH.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys

CAPABILITY_PREFIX = "dev.ucp."
META_KEYS = {
  "capability",
  "schema",
  "op",
  "direction",
  "actor",
  "authored_at",
  "description",
}
DIRECTION_ACTORS = {
  "request": ("platform", "business"),
  "response": ("business", "platform"),
}


def load_json(path: Path):
  """Read a JSON file; return None if unreadable or malformed."""
  try:
    return json.loads(path.read_text(encoding="utf-8"))
  except (OSError, ValueError):
    return None


def relative_refs(node) -> list[str]:
  """Collect relative $ref targets inside a parsed schema document."""
  refs: list[str] = []

  def walk(value) -> None:
    if isinstance(value, dict):
      ref = value.get("$ref")
      if isinstance(ref, str) and ref and not ref.startswith(("#", "http")):
        refs.append(ref.split("#", 1)[0])
      for child in value.values():
        walk(child)
    elif isinstance(value, list):
      for child in value:
        walk(child)

  walk(node)
  return refs


def cap_closure(schemas_root: Path, entry: str) -> tuple[set[str], list[str]]:
  """Return the transitive relative-$ref file closure of one schema entry."""
  root = schemas_root.resolve()
  start = root / f"{entry}.json"
  todo = [start] if start.is_file() else []
  seen: set[str] = set()
  broken: list[str] = []
  while todo:
    path = todo.pop()
    rel = path.relative_to(root).as_posix()
    if rel in seen:
      continue
    seen.add(rel)
    schema = load_json(path)
    if not isinstance(schema, dict):
      continue
    for ref in relative_refs(schema):
      target = (path.parent / ref).resolve()
      try:
        target_rel = target.relative_to(root).as_posix()
      except ValueError:
        broken.append(f"{rel} -> {ref} (outside schemas root)")
        continue
      if not target.is_file():
        broken.append(f"{rel} -> {target_rel} (missing)")
        continue
      todo.append(target)
  return seen, broken


def discover_capabilities(schemas_root: Path) -> dict[str, str]:
  """Map capability name -> its entry path relative to the schemas root."""
  root = schemas_root.resolve()
  caps: dict[str, str] = {}
  for path in sorted(root.rglob("*.json")):
    schema = load_json(path)
    if isinstance(schema, dict) and str(schema.get("name", "")).startswith(
      CAPABILITY_PREFIX
    ):
      caps[schema["name"]] = path.relative_to(root).with_suffix("").as_posix()
  return caps


def composed_capabilities(schemas_root: Path) -> dict[str, set[str]]:
  """Map capability name -> extension files composing onto it via $defs."""
  root = schemas_root.resolve()
  result: dict[str, set[str]] = {}
  for path in sorted(root.rglob("*.json")):
    schema = load_json(path)
    if not isinstance(schema, dict):
      continue
    rel = path.relative_to(root).with_suffix("").as_posix()
    for key in schema.get("$defs", {}):
      if str(key).startswith(CAPABILITY_PREFIX):
        result.setdefault(key, set()).add(rel)
  return result


def closure_by_capability(schemas_root: Path) -> dict[str, set[str]]:
  """Files whose content can affect each capability's own wire contract.

  Shared $ref targets are included, so a change to common/types/message.json
  registers on every capability whose entry references it. Composing extensions
  are tracked separately as dependents rather than inflating the root's own
  closure.
  """
  root = schemas_root.resolve()
  caps = discover_capabilities(root)
  return {name: cap_closure(root, entry)[0] for name, entry in caps.items()}


def diff_schemas(base_root: Path, head_root: Path) -> dict[str, list[str]]:
  """List added, removed, and modified JSON files between two snapshots."""
  base_root, head_root = base_root.resolve(), head_root.resolve()

  def index(root: Path) -> dict[str, object]:
    return {
      p.relative_to(root).as_posix(): load_json(p) for p in root.rglob("*.json")
    }

  old, new = index(base_root), index(head_root)
  added = sorted(new.keys() - old.keys())
  removed = sorted(old.keys() - new.keys())
  modified = sorted(k for k in old.keys() & new.keys() if old[k] != new[k])
  return {"added": added, "removed": removed, "modified": modified}


def affected_capabilities(base_root: Path, head_root: Path) -> dict[str, dict]:
  """Return capabilities whose closure changed between snapshots."""
  diff = diff_schemas(base_root, head_root)
  changed = set(diff["added"] + diff["removed"] + diff["modified"])
  base_closures = closure_by_capability(base_root)
  head_closures = closure_by_capability(head_root)
  base_caps = discover_capabilities(base_root)
  head_caps = discover_capabilities(head_root)
  result: dict[str, dict] = {}
  for name in sorted(base_closures.keys() | head_closures.keys()):
    files = base_closures.get(name, set()) | head_closures.get(name, set())
    hit = sorted(files & changed)
    if hit:
      entry = head_caps.get(name) or base_caps.get(name)
      result[name] = {
        "changed_files": hit,
        "direct": entry is not None and f"{entry}.json" in hit,
      }
  return result, diff


def catalog_fixtures(fixtures_dir: Path) -> list[dict]:
  """Load every *.meta.json and its sibling payload."""
  if not fixtures_dir.is_dir():
    return []
  fixtures = []
  for meta_path in sorted(fixtures_dir.rglob("*.meta.json")):
    meta = load_json(meta_path)
    stem = meta_path.name[: -len(".meta.json")]
    payload = meta_path.with_name(f"{stem}.json")
    if not isinstance(meta, dict) or not payload.is_file():
      continue
    unknown = set(meta) - META_KEYS
    if unknown:
      raise ValueError(f"{meta_path}: unknown meta keys {sorted(unknown)}")
    for required in ("capability", "schema", "op", "direction", "authored_at"):
      if not meta.get(required):
        raise ValueError(f"{meta_path}: missing required meta key '{required}'")
    if meta["authored_at"] not in ("base", "head"):
      raise ValueError(
        f"{meta_path}: authored_at must be 'base' or 'head' "
        f"(got '{meta['authored_at']}')"
      )
    fixtures.append({"meta": meta, "payload": payload})
  return fixtures


def validate_fixture(
  ucp_schema: str, schemas_root: Path, meta: dict, payload: Path
) -> dict:
  """Run ucp-schema validate on one fixture against one snapshot."""
  schema_file = schemas_root.resolve() / f"{meta['schema']}.json"
  cmd = [
    ucp_schema,
    "validate",
    str(payload.resolve()),
    "--schema",
    str(schema_file),
    f"--{meta['direction']}",
    "--op",
    meta["op"],
    "--json",
  ]
  try:
    proc = subprocess.run(
      cmd,
      capture_output=True,
      text=True,
      encoding="utf-8",
      cwd=str(schemas_root.resolve().parent),
      check=False,
    )
  except OSError as error:
    raise RuntimeError(f"Cannot run {ucp_schema}: {error}") from None
  try:
    verdict = json.loads(proc.stdout)
  except ValueError:
    raise RuntimeError(
      f"ucp-schema validate produced no JSON for {payload.name}: "
      f"{proc.stderr.strip()}"
    ) from None
  errors = verdict.get("errors", [])[:3]
  return {
    "valid": bool(verdict.get("valid", False)),
    "errors": [
      {"path": e.get("path", ""), "message": e.get("message", "")}
      for e in errors
    ],
  }


def upgrade_guidance(direction: str, old_to_new_ok: bool, new_to_old_ok: bool):
  """Translate the two directional results into an upgrade order."""
  sender, receiver = DIRECTION_ACTORS.get(direction, ("sender", "receiver"))
  if old_to_new_ok and new_to_old_ok:
    return {
      "status": "compatible",
      "upgrade_first": [],
      "guidance": (
        f"No {direction} contract change detected by the fixtures; "
        f"{sender} and {receiver} can upgrade independently."
      ),
    }
  if old_to_new_ok and not new_to_old_ok:
    return {
      "status": "breaking_for_new_sender",
      "upgrade_first": [receiver],
      "guidance": (
        f"New {sender} payload fails the old schema, but old {sender} "
        f"payload passes the new schema: {receiver} must upgrade first."
      ),
    }
  if not old_to_new_ok and new_to_old_ok:
    return {
      "status": "breaking_for_old_sender",
      "upgrade_first": [sender],
      "guidance": (
        f"Old {sender} payload fails the new schema, but new {sender} "
        f"payload passes the old schema: {sender} must upgrade first, "
        f"{receiver} must wait before requiring the new contract."
      ),
    }
  return {
    "status": "incompatible_both_directions",
    "upgrade_first": [sender, receiver],
    "guidance": (
      f"Both payload generations fail the opposite schema for {direction}; "
      f"{sender} and {receiver} must upgrade together."
    ),
  }


def build_manifest(args) -> tuple[dict, list[str]]:
  """Build the compatibility manifest and a list of strict-mode errors."""
  base_root, head_root = Path(args.base_schemas), Path(args.head_schemas)
  if not base_root.is_dir() or not head_root.is_dir():
    raise ValueError("Both --base-schemas and --head-schemas must be dirs")

  caps, diff = affected_capabilities(base_root, head_root)
  fixtures = catalog_fixtures(Path(args.fixtures))
  declarations = load_json(Path(args.declarations)) or {}
  dependents = composed_capabilities(base_root)
  for name, exts in composed_capabilities(head_root).items():
    dependents.setdefault(name, set()).update(exts)
  errors: list[str] = []
  capabilities_out: list[dict] = []

  for name, info in caps.items():
    decl = declarations.get(name)
    if args.strict and decl is None and info["direct"]:
      errors.append(
        f"{name}: directly changed capability has no compatibility declaration"
      )

    directions_out = {}
    for direction in ("request", "response"):
      cases = [
        f
        for f in fixtures
        if f["meta"]["capability"] == name
        and f["meta"]["direction"] == direction
      ]
      if not cases:
        continue
      matrix = []
      for case in cases:
        meta = case["meta"]
        payload = case["payload"]
        cells = {
          "base_payload_base_schema": validate_fixture(
            args.ucp_schema, base_root, meta, payload
          ),
          "base_payload_head_schema": validate_fixture(
            args.ucp_schema, head_root, meta, payload
          ),
          "head_payload_base_schema": validate_fixture(
            args.ucp_schema, base_root, meta, payload
          ),
          "head_payload_head_schema": validate_fixture(
            args.ucp_schema, head_root, meta, payload
          ),
        }
        authored_at = meta["authored_at"]
        matrix.append(
          {
            "fixture": payload.name,
            "description": meta.get("description", ""),
            "authored_at": authored_at,
            "base_payload_base_schema": "pass"
            if cells["base_payload_base_schema"]["valid"]
            else "fail",
            "base_payload_head_schema": "pass"
            if cells["base_payload_head_schema"]["valid"]
            else "fail",
            "head_payload_base_schema": "pass"
            if cells["head_payload_base_schema"]["valid"]
            else "fail",
            "head_payload_head_schema": "pass"
            if cells["head_payload_head_schema"]["valid"]
            else "fail",
            "failures_under_head": cells["base_payload_head_schema"]["errors"]
            if authored_at == args.base_version
            and not cells["base_payload_head_schema"]["valid"]
            else [],
          }
        )

      # Old payload = fixtures authored at base; new payload = authored at head.
      # The two cross-version cells are the directional compatibility evidence.
      old_fix = [m for m in matrix if m["authored_at"] == "base"]
      new_fix = [m for m in matrix if m["authored_at"] == "head"]
      old_to_new = any(m["base_payload_head_schema"] == "fail" for m in old_fix)
      new_to_old = any(m["head_payload_base_schema"] == "fail" for m in new_fix)
      guidance = upgrade_guidance(direction, not old_to_new, not new_to_old)
      declared = (decl or {}).get(direction)
      if args.strict and declared is not None:
        breaking = old_to_new or new_to_old
        if declared == "compatible" and breaking:
          errors.append(
            f"{name}/{direction}: declared compatible, "
            "but fixtures show a break"
          )
        elif declared in ("breaking", "incompatible") and not breaking:
          errors.append(
            f"{name}/{direction}: declared {declared}, "
            "but fixtures show no break"
          )
      directions_out[direction] = {
        **guidance,
        "declared": declared,
        "fixtures": matrix,
      }

    capabilities_out.append(
      {
        "capability": name,
        "direct_change": info["direct"],
        "changed_files": info["changed_files"],
        "composed_extensions": sorted(dependents.get(name, ())),
        "declared_schema_version": (decl or {}).get("schema_version"),
        "directions": directions_out,
        "migration": (decl or {}).get("migration"),
        "version_guidance": (decl or {}).get("version_guidance"),
      }
    )

  manifest = {
    "schema": "ucp-compatibility-manifest/v0",
    "from": {"version": args.base_version, "commit": args.base_commit},
    "to": {"version": args.head_version, "commit": args.head_commit},
    "diff": diff,
    "capabilities": capabilities_out,
    "implementer_guidance": build_guidance(
      capabilities_out, args.base_version, args.head_version
    ),
    "limitations": (
      "Fixtures prove declared payloads' behavior under both snapshots; they "
      "cannot prove that no possible payload breaks. Implementers declare the "
      "versions they actually support."
    ),
  }
  return manifest, errors


def build_guidance(capabilities: list[dict], base: str, head: str) -> list[str]:
  """Produce human-readable version suggestions for SDK consumers."""
  lines = []
  for cap in capabilities:
    parts = []
    for direction, info in cap["directions"].items():
      if info["status"] != "compatible":
        order = "; ".join(info["upgrade_first"])
        parts.append(f"{direction}: {info['status']} ({order})")
    if not parts:
      continue
    default = (
      f"Keep {base} profile entries until all counterparties "
      f"have upgraded to {head}."
    )
    lines.append(
      f"{cap['capability']}: {', '.join(parts)}. "
      f"{cap.get('version_guidance') or default}"
    )
  return lines


def render_summary(manifest: dict) -> str:
  """Render a GitHub step summary of the manifest."""
  lines = [
    "## Compatibility manifest (prototype)",
    "",
    f"From `{manifest['from']['version']}` "
    f"(`{manifest['from']['commit'][:12]}`) to "
    f"`{manifest['to']['version']}` (`{manifest['to']['commit'][:12]}`)",
    "",
    f"Changed schema files: {len(manifest['diff']['modified'])} modified, "
    f"{len(manifest['diff']['added'])} added, "
    f"{len(manifest['diff']['removed'])} removed.",
    "",
    "| Capability | Direction | Status | Upgrade first |",
    "| --- | --- | --- | --- |",
  ]
  for cap in manifest["capabilities"]:
    for direction, info in cap["directions"].items():
      lines.append(
        f"| `{cap['capability']}` | {direction} | `{info['status']}` | "
        f"{', '.join(info['upgrade_first']) or 'independent'} |"
      )
  lines.extend(["", "### Version suggestions for implementers", ""])
  if manifest["implementer_guidance"]:
    lines.extend(f"- {line}" for line in manifest["implementer_guidance"])
  else:
    lines.append("- No directional contract breaks detected by the fixtures.")
  indirect = [
    c["capability"] for c in manifest["capabilities"] if not c["direct_change"]
  ]
  if indirect:
    lines.extend(
      [
        "",
        "### Indirectly affected via shared `$ref`s (review, no fixtures yet)",
        "",
        ", ".join(f"`{name}`" for name in indirect),
      ]
    )
  lines.extend(["", f"> {manifest['limitations']}", ""])
  return "\n".join(lines)


def main() -> int:
  """Parse arguments, write the manifest, and return an exit code."""
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--base-schemas", required=True)
  parser.add_argument("--head-schemas", required=True)
  parser.add_argument("--fixtures", default="compatibility/fixtures")
  parser.add_argument(
    "--declarations", default="compatibility/declarations.json"
  )
  parser.add_argument("--out", default="compatibility-manifest.json")
  parser.add_argument("--summary-out")
  parser.add_argument("--base-version", default="base")
  parser.add_argument("--head-version", default="head")
  parser.add_argument("--base-commit", default="")
  parser.add_argument("--head-commit", default="")
  parser.add_argument("--ucp-schema", default="ucp-schema")
  parser.add_argument("--strict", action="store_true")
  args = parser.parse_args()

  try:
    manifest, errors = build_manifest(args)
  except (ValueError, RuntimeError) as error:
    print(f"error: {error}", file=sys.stderr)
    return 1

  out = Path(args.out)
  out.parent.mkdir(parents=True, exist_ok=True)
  out.write_text(
    json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    encoding="utf-8",
  )
  if args.summary_out:
    summary = Path(args.summary_out)
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text(render_summary(manifest) + "\n", encoding="utf-8")
  print(f"Wrote {out} ({len(manifest['capabilities'])} affected capabilities)")
  for line in manifest["implementer_guidance"]:
    print(f"  - {line}")
  if errors:
    print("\nCompatibility check errors:", file=sys.stderr)
    for error in errors:
      print(f"  - {error}", file=sys.stderr)
    return 1 if args.strict else 0
  return 0


if __name__ == "__main__":
  sys.exit(main())
