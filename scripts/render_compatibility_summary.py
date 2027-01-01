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

"""Render the human-readable compatibility summary from a manifest.

Layout and wording live in `templates/compatibility_summary.md.tmpl` and are
filled with `string.Template` (stdlib only). The manifest JSON itself stays
canonical: capability -> direction -> four-cell fixture matrix. This module
only formats actor-oriented views of those same facts.
"""

import argparse
import json
from pathlib import Path
from string import Template
import sys

TEMPLATE_PATH = (
  Path(__file__).resolve().parent / "templates/compatibility_summary.md.tmpl"
)


def crossing_results(info: dict) -> tuple[str, str]:
  """Return (from-payload x to-schema, to-payload x from-schema) verdicts."""
  fixtures = info.get("fixtures", [])
  old_to_new = (
    "fail"
    if any(f.get("base_payload_head_schema") == "fail" for f in fixtures)
    else "pass"
  )
  new_to_old = (
    "fail"
    if any(f.get("head_payload_base_schema") == "fail" for f in fixtures)
    else "pass"
  )
  return old_to_new, new_to_old


def actor_columns(direction: str, actor: str, old_to_new: str, new_to_old: str):
  """Map crossings to (you on head, you on base) for one actor."""
  # response: Business sends, Platform receives; request: Platform sends,
  # Business receives. The first column is the actor's own head-version payload
  # (as sender) or the counterparty's base-version payload (as receiver).
  if direction == "response":
    return (
      (new_to_old, old_to_new)
      if actor == "business"
      else (
        old_to_new,
        new_to_old,
      )
    )
  return (
    (new_to_old, old_to_new)
    if actor == "platform"
    else (
      old_to_new,
      new_to_old,
    )
  )


def role_label(direction: str, actor: str) -> str:
  """Label the wire direction with the actor's send/receive role."""
  sends = (
    (actor == "business") if direction == "response" else (actor == "platform")
  )
  return f"{direction} ({'send' if sends else 'receive'})"


def build_rows(manifest: dict, actor: str) -> list[str]:
  """Build Markdown table rows for one actor's perspective."""
  rows: list[str] = []
  for cap in manifest["capabilities"]:
    for direction, info in cap["directions"].items():
      old_to_new, new_to_old = crossing_results(info)
      you_head, you_base = actor_columns(
        direction, actor, old_to_new, new_to_old
      )
      compatible = (
        "Yes" if old_to_new == "pass" and new_to_old == "pass" else "No"
      )
      rows.append(
        f"| `{cap['capability']}` | {role_label(direction, actor)} "
        f"| {you_head} | {you_base} | {compatible} |"
      )
  return rows


def build_incompatible_lines(manifest: dict) -> list[str]:
  """List only the capabilities that fail a mixed-version pairing."""
  base, head = manifest["from"]["version"], manifest["to"]["version"]
  lines: list[str] = []
  for cap in manifest["capabilities"]:
    breaks = []
    for direction, info in cap["directions"].items():
      old_to_new, new_to_old = crossing_results(info)
      if old_to_new == "pass" and new_to_old == "pass":
        continue
      sender = "Business" if direction == "response" else "Platform"
      receiver = "Platform" if direction == "response" else "Business"
      failed = []
      if old_to_new == "fail":
        failed.append(f"{base} {sender} &rarr; {head} {receiver}")
      if new_to_old == "fail":
        failed.append(f"{head} {sender} &rarr; {base} {receiver}")
      breaks.append(f"{direction}: {', '.join(failed)} fail")
    if breaks:
      lines.append(f"- `{cap['capability']}` - {'; '.join(breaks)}")
  if not lines:
    lines.append(
      f"- None. All witnessed capabilities remain compatible with a "
      f"{base} counterparty."
    )
  return lines


def render(manifest: dict) -> str:
  """Render the Markdown summary for a compatibility manifest."""
  template = Template(TEMPLATE_PATH.read_text(encoding="utf-8"))
  base = manifest["from"]["version"]
  head = manifest["to"]["version"]
  diff = manifest.get("diff", {})
  indirect = [
    c["capability"]
    for c in manifest["capabilities"]
    if not c.get("direct_change")
  ]
  return template.substitute(
    from_version=base,
    to_version=head,
    from_commit=manifest["from"]["commit"][:12],
    to_commit=manifest["to"]["commit"][:12],
    modified=len(diff.get("modified", [])),
    added=len(diff.get("added", [])),
    removed=len(diff.get("removed", [])),
    incompatible_lines="\n".join(build_incompatible_lines(manifest)),
    business_rows="\n".join(build_rows(manifest, "business")),
    platform_rows="\n".join(build_rows(manifest, "platform")),
    indirect_line=", ".join(f"`{name}`" for name in indirect) or "None.",
    limitations=manifest.get("limitations", ""),
  )


def main() -> int:
  """Render a manifest JSON file to Markdown."""
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("manifest", help="Path to compatibility-manifest.json")
  parser.add_argument(
    "-o", "--output", help="Write to this file instead of stdout"
  )
  args = parser.parse_args()

  try:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    text = render(manifest)
  except (OSError, ValueError, KeyError) as error:
    print(f"error: {error}", file=sys.stderr)
    return 1
  if args.output:
    Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(f"Wrote {args.output}")
  else:
    print(text)
  return 0


if __name__ == "__main__":
  sys.exit(main())
