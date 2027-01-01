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

"""Variant A: extract compatibility witnesses from SDK-scoped in-repo sources.

Given two full `ucp/` snapshot roots (`--base-dir`, `--head-dir`), derive the
capability scope from the same `source/schemas` tree compiled by
`ucp-schema generate-openapi --vertical shopping` in python-sdk, then collect
witness payloads from:

  1. `<root>/scripts/scaffolds/*.json`
  2. `<root>/docs/**/*.md` annotated `<!-- ucp:example -->` blocks
  3. `<root>/reference/transcripts/*.md` HTTP/MCP transcripts

Output is a fixture directory in the shape consumed by
`scripts/compatibility_manifest.py --fixtures <dir>`: one payload plus one
`.meta.json` sidecar per witness, tagged `authored_at: base|head`.

No third-party Python dependencies; requires `ucp-schema` for scope derivation
only when resolving schema names (files are read directly for speed).
"""

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_examples as v  # noqa: E402

VERTICAL = "shopping"
DEFAULT_MAX = 4
SOURCE_PRIORITY = {"scaffold": 0, "doc": 1, "transcript": 2}
DIRECTION_ACTORS = {
  "request": "platform",
  "response": "business",
}
OP_FROM_PREFIX = (
  ("create", "create"),
  ("update", "update"),
  ("complete", "complete"),
  ("cancel", "cancel"),
  ("search", "search"),
  ("lookup", "lookup"),
  ("get", "read"),
)
HTTP_LINE_RE = re.compile(
  r"^(GET|POST|PUT|PATCH|DELETE)\s+(\S+)\s+HTTP/|^HTTP/"
)


def load_json(path: Path):
  """Read JSON, returning None on failure."""
  try:
    return json.loads(path.read_text(encoding="utf-8"))
  except (OSError, ValueError):
    return None


def relative_refs(node) -> list[str]:
  """Collect relative $ref targets in a parsed schema document."""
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


def sdk_scope(root: Path) -> set[str]:
  """Return schema rel paths in the SDK's `--vertical shopping` compilation.

  Mirrors `ucp-schema generate-openapi --schema-dir <root>/source/schemas
  --vertical shopping`: the chosen vertical, the shared common/transports
  namespaces, root meta-schemas, and their transitive relative `$ref` closure.
  Other verticals are excluded unless referenced by the closure.
  """
  schemas = root / "source/schemas"
  if not schemas.is_dir():
    return set()
  todo: list[Path] = []
  for sub in (VERTICAL, "common", "transports"):
    d = schemas / sub
    if d.is_dir():
      todo.extend(sorted(d.rglob("*.json")))
  todo.extend(sorted(schemas.glob("*.json")))
  seen: set[str] = set()
  while todo:
    path = todo.pop().resolve()
    try:
      rel = path.relative_to(schemas.resolve()).as_posix()
    except ValueError:
      continue
    if rel in seen:
      continue
    seen.add(rel)
    data = load_json(path)
    if not isinstance(data, dict):
      continue
    for ref in relative_refs(data):
      todo.append(path.parent / ref)
  return seen


def capability_of(schemas: Path, rel_no_ext: str) -> str | None:
  """Read a schema's `name` (capability identifier), if present."""
  data = load_json(schemas / f"{rel_no_ext}.json")
  if isinstance(data, dict) and str(data.get("name", "")).startswith(
    "dev.ucp."
  ):
    return data["name"]
  return None


def valid_shape(
  schemas: Path, rel_no_ext: str, op: str, direction: str
) -> bool:
  """Check that (op, direction) maps to an authored operation shape."""
  data = load_json(schemas / f"{rel_no_ext}.json")
  if not isinstance(data, dict):
    return False
  if "properties" in data:
    return True
  return f"{op}_{direction}" in data.get("$defs", {})


def witness(
  capability: str,
  schema: str,
  op: str,
  direction: str,
  payload,
  description: str,
  source: str,
) -> dict | None:
  """Build a witness record, rejecting non-dict payloads."""
  if not isinstance(payload, dict) or not capability:
    return None
  return {
    "capability": capability,
    "schema": schema,
    "op": op,
    "direction": direction,
    "actor": DIRECTION_ACTORS.get(direction, "sender"),
    "description": description,
    "source": source,
    "payload": payload,
  }


def from_scaffolds(root: Path, scope: set[str]) -> list[dict]:
  """Load canonical payloads keyed 1:1 to source/schemas entries."""
  scaffolds = root / "scripts/scaffolds"
  schemas = root / "source/schemas"
  if not scaffolds.is_dir():
    return []
  result: list[dict] = []
  for path in sorted(scaffolds.glob("*.json")):
    data = load_json(path)
    if not isinstance(data, dict):
      continue
    stem = path.stem
    matched = False
    for rel in sorted(scope):
      prefix = rel.removesuffix(".json").replace("/", "_")
      if not (stem == prefix or stem.startswith(f"{prefix}_")):
        continue
      suffix = stem[len(prefix) :]
      for direction in ("request", "response"):
        tail = suffix.removeprefix(f"_{direction}")
        if tail == suffix:
          continue
        op = tail.removeprefix("_") if tail else "read"
        if not valid_shape(schemas, rel.removesuffix(".json"), op, direction):
          continue
        capability = capability_of(schemas, rel.removesuffix(".json"))
        if capability:
          item = witness(
            capability,
            rel.removesuffix(".json"),
            op,
            direction,
            data,
            f"scaffold: {path.name}",
            "scaffold",
          )
          if item:
            result.append(item)
        matched = True
      if matched:
        break
  return result


def from_docs(root: Path, scope: set[str]) -> list[dict]:
  """Extract annotated JSON examples and merge with their scaffolds."""
  docs = root / "docs"
  schemas = root / "source/schemas"
  scaffolds = root / "scripts/scaffolds"
  if not docs.is_dir():
    return []
  result: list[dict] = []
  for md in sorted(docs.rglob("*.md")):
    for block in v.extract_blocks(md):
      ann = block.get("annotation")
      if block.get("error") or not ann or ann.get("_error") or ann.get("skip"):
        continue
      schema_path = ann.get("schema")
      if not schema_path or f"{schema_path}.json" not in scope:
        continue
      capability = capability_of(schemas, schema_path)
      if not capability:
        continue
      op = ann["op"]
      direction = ann["direction"]
      if not valid_shape(schemas, schema_path, op, direction):
        continue
      extract_path = ann.get("extract", "$")
      target_path = ann.get("target")
      try:
        parsed = v.parse_example(block["content"])
        example = v.jsonpath_get(parsed, extract_path)
      except (ValueError, KeyError, IndexError, TypeError):
        continue
      if (
        example == {}
        and direction == "request"
        and op in ("read", "cancel")
        and target_path is None
      ):
        continue
      stripped, ellipsis_paths = v.strip_ellipsis(example)
      # Elided examples are illustrations, not complete wire payloads; their
      # omitted content cannot be reconstructed without validation.
      if ellipsis_paths:
        continue
      scaffold = v.load_scaffold(schema_path, direction, op, scaffolds) or {}
      try:
        if target_path:
          host = v.enclosing_object(parsed, extract_path, target_path)
          if host is not None:
            host, host_elided = v.strip_ellipsis(host)
            if host_elided:
              continue
            merged = v.deep_merge(scaffold, host)
          else:
            merged = json.loads(json.dumps(scaffold))
          v.jsonpath_set(merged, target_path, stripped)
        else:
          if isinstance(example, dict) and isinstance(scaffold, dict):
            scaffold = {k: val for k, val in scaffold.items() if k in example}
          merged = v.deep_merge(scaffold, stripped)
      except (KeyError, IndexError, TypeError):
        continue
      raw = load_json(schemas / f"{schema_path}.json") or {}
      defs = raw.get("$defs", {})
      validation_schema = (
        defs.get(f"{op}_{direction}", raw) if "properties" not in raw else raw
      )
      if v.check_coverage(merged, validation_schema):
        continue
      rel = md.relative_to(root).as_posix()
      item = witness(
        capability,
        schema_path,
        op,
        direction,
        merged,
        f"doc: {rel}:{block['line']}",
        "doc",
      )
      if item:
        result.append(item)
  return result


def operation_index(
  root: Path, scope: set[str]
) -> dict[tuple[str, str, str], dict]:
  """Map (method, path, direction) to schema/op metadata from REST binding."""
  openapi = load_json(root / "source/services/shopping/rest.openapi.json")
  schemas = root / "source/schemas"
  if not isinstance(openapi, dict):
    return {}
  index: dict[tuple[str, str, str], dict] = {}
  for path, item in openapi.get("paths", {}).items():
    for method, op_data in item.items():
      if method.lower() not in ("get", "post", "put", "patch", "delete"):
        continue
      op_id = op_data.get("operationId", "")
      op = next(
        (name for prefix, name in OP_FROM_PREFIX if op_id.startswith(prefix)),
        "read",
      )
      for direction in ("request", "response"):
        container = (
          op_data.get("requestBody", {})
          if direction == "request"
          else next(iter(op_data.get("responses", {}).values()), {})
        )
        content = (
          container.get("content", {}) if isinstance(container, dict) else {}
        )
        ref = (
          content.get("application/json", {}).get("schema", {}).get("$ref", "")
        )
        if not ref.startswith("#/components/schemas/"):
          continue
        comp = ref.removeprefix("#/components/schemas/").removesuffix(
          "_response"
        )
        if f"shopping/{comp}.json" not in scope:
          continue
        capability = capability_of(schemas, f"shopping/{comp}")
        if capability:
          index[(method.upper(), path, direction)] = {
            "capability": capability,
            "schema": f"shopping/{comp}",
            "op": op,
            "direction": direction,
          }
  return index


def from_transcripts(root: Path, scope: set[str]) -> list[dict]:
  """Extract HTTP bodies from reference transcripts via the REST binding."""
  transcripts = root / "reference/transcripts"
  index = operation_index(root, scope)
  if not transcripts.is_dir() or not index:
    return []
  result: list[dict] = []
  current: dict | None = None
  for md in sorted(transcripts.glob("*.md")):
    lines = md.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
      if not lines[i].startswith("```http"):
        i += 1
        continue
      body_lines: list[str] = []
      i += 1
      while i < len(lines) and not lines[i].startswith("```"):
        body_lines.append(lines[i])
        i += 1
      i += 1
      content = "\n".join(body_lines)
      first = content.lstrip().split("\n")[0] if content.strip() else ""
      match = HTTP_LINE_RE.match(first)
      if match and match.group(2):
        req = index.get((match.group(1), match.group(2), "request"))
        current = (
          {**req, "method": match.group(1), "path": match.group(2)}
          if req
          else None
        )
        continue
      if first.startswith("HTTP/"):
        status_match = re.match(r"HTTP/\S+\s+(\d{3})", first)
        ok = (
          current is not None
          and status_match is not None
          and status_match.group(1).startswith("2")
        )
        meta = (
          index.get((current["method"], current["path"], "response"))
          if ok
          else None
        )
        current = None
      elif current is None:
        continue
      else:
        meta = current
      if meta is None:
        continue
      if "\n\n" not in content:
        continue
      raw = content.split("\n\n", 1)[1].strip()
      try:
        payload = json.loads(v.reduce_to_canonical_json(raw))
      except ValueError:
        continue
      raw = load_json(root / "source/schemas" / f"{meta['schema']}.json") or {}
      defs = raw.get("$defs", {})
      validation_schema = (
        defs.get(f"{meta['op']}_{meta['direction']}", raw)
        if "properties" not in raw
        else raw
      )
      if v.check_coverage(payload, validation_schema):
        continue
      rel = md.relative_to(root).as_posix()
      item = witness(
        meta["capability"],
        meta["schema"],
        meta["op"],
        meta["direction"],
        payload,
        f"transcript: {rel}:{i}",
        "transcript",
      )
      if item:
        result.append(item)
  return result


def shape_signature(payload: dict) -> tuple:
  """Top-level discriminant signature for structural diversity."""
  discriminants = ("status", "type", "code", "severity", "result")
  return (
    tuple(sorted(payload.keys())),
    tuple(
      (key, str(payload[key]))
      for key in discriminants
      if isinstance(payload.get(key), (str, int, bool))
    ),
  )


def dedupe_and_cap(witnesses: list[dict], max_per_direction: int) -> list[dict]:
  """Dedupe by payload content and cap witnesses per direction by shape."""
  unique: dict[tuple, dict] = {}
  for item in witnesses:
    key = (
      item["capability"],
      item["schema"],
      item["op"],
      item["direction"],
      json.dumps(item["payload"], sort_keys=True),
    )
    prior = unique.get(key)
    if (
      prior is None
      or SOURCE_PRIORITY[item["source"]] < SOURCE_PRIORITY[prior["source"]]
    ):
      unique[key] = item
  by_direction: dict[tuple[str, str, str], list[dict]] = {}
  for item in unique.values():
    key = (item["capability"], item["op"], item["direction"])
    by_direction.setdefault(key, []).append(item)
  kept: list[dict] = []
  for items in by_direction.values():
    items.sort(
      key=lambda x: (
        SOURCE_PRIORITY[x["source"]],
        len(json.dumps(x["payload"], sort_keys=True)),
        x["description"],
      )
    )
    # Round-robin across distinct top-level shapes before duplicating a shape.
    buckets: dict[tuple, list[dict]] = {}
    for item in items:
      buckets.setdefault(shape_signature(item["payload"]), []).append(item)
    ordered: list[dict] = []
    while (
      sum(len(b) for b in buckets.values()) > len(ordered)
      and len(ordered) < max_per_direction
    ):
      for sig in list(buckets):
        if buckets[sig] and len(ordered) < max_per_direction:
          ordered.append(buckets[sig].pop(0))
    kept.extend(ordered)
  return kept


def write_witnesses(witnesses: list[dict], tag: str, out: Path) -> None:
  """Write payload + meta sidecars in compatibility_manifest.py's format."""
  dir_tag = out / tag
  dir_tag.mkdir(parents=True, exist_ok=True)
  counts: dict[tuple[str, str, str], int] = {}
  for item in witnesses:
    key = (item["capability"], item["op"], item["direction"])
    counts[key] = counts.get(key, 0) + 1
    name = (
      f"{item['op']}.{item['direction']}."
      f"{item['source']}-{counts[key]:03d}.json"
    )
    dest = dir_tag / item["capability"] / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
      json.dumps(item["payload"], indent=2, ensure_ascii=False) + "\n",
      encoding="utf-8",
    )
    meta = {k: val for k, val in item.items() if k != "payload"}
    meta["authored_at"] = tag
    dest.with_name(f"{dest.stem}.meta.json").write_text(
      json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
      encoding="utf-8",
    )


def collect(root: Path, tag: str, max_per_direction: int) -> list[dict]:
  """Collect, dedupe, and cap all witnesses from one snapshot root."""
  scope = sdk_scope(root)
  raw = (
    from_scaffolds(root, scope)
    + from_docs(root, scope)
    + from_transcripts(root, scope)
  )
  return dedupe_and_cap(raw, max_per_direction)


def main() -> int:
  """Extract witnesses from two snapshot roots and write a fixture tree."""
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--base-dir", required=True)
  parser.add_argument("--head-dir", required=True)
  parser.add_argument("--out", required=True)
  parser.add_argument("--max-per-direction", type=int, default=DEFAULT_MAX)
  args = parser.parse_args()

  base, head = Path(args.base_dir), Path(args.head_dir)
  out = Path(args.out)
  for tag, root in (("base", base), ("head", head)):
    if not root.is_dir():
      print(f"error: missing snapshot root: {root}", file=sys.stderr)
      return 1
    kept = collect(root, tag, args.max_per_direction)
    write_witnesses(kept, tag, out)
    sources: dict[str, int] = {}
    for item in kept:
      sources[item["source"]] = sources.get(item["source"], 0) + 1
    print(f"{tag}: {len(kept)} witnesses ({sources})")
  return 0


if __name__ == "__main__":
  sys.exit(main())
