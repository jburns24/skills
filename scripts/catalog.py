#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""
Remote skill catalog manager

CRUD utility for catalog.yaml, the human-authored manifest of remote agent
skills tracked by this repo. Resolves a git ref to a pinned commit SHA via the
`gh` CLI so entries stay reproducible.

Usage:
    uv run scripts/catalog.py <command> [options]

Commands:
    add <repo>      Resolve a ref to a SHA and append a new entry
    remove <name>   Delete an entry by name
    list            Show all entries as an aligned table (--json for machine output)
    show <name>     Show full details for one entry
    update [name]   Re-resolve the ref to the latest SHA (--all for every entry)
    edit <name>     Edit description/depends metadata without touching the SHA
    validate        Schema-check the manifest (non-zero exit on failure)

Skills may declare `depends: [other-skill-name, ...]` — a reference for humans
and agents reading the skill (e.g. "install X before this one"), not a build
dependency: every entry is vendored independently regardless of order, so
`depends` is informational only. `validate` checks that every referenced name
exists in the catalog and that no dependency cycle exists.

Runs with `uv run scripts/catalog.py ...` (PEP 723 metadata declares PyYAML),
or under any venv with `pyyaml` installed.
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone

import yaml

DEFAULT_FILE = "catalog.yaml"
SCHEMA_VERSION = 1
REQUIRED_FIELDS = ("name", "repo", "path", "ref", "sha")
# Deterministic key order on write so diffs stay clean.
KEY_ORDER = ("name", "repo", "path", "ref", "sha", "description", "depends", "updated")


def parse_depends(raw):
    """Comma-separated names -> deduped list, preserving order. Empty/None -> []."""
    if not raw:
        return []
    seen = []
    for part in raw.split(","):
        name = part.strip()
        if name and name not in seen:
            seen.append(name)
    return seen


def run(cmd, check=True):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if check and result.returncode != 0:
        stderr = result.stderr.strip() or result.stdout.strip()
        print(f"error: `{' '.join(cmd)}` failed: {stderr}", file=sys.stderr)
        sys.exit(1)
    return result.stdout.strip()


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def short(sha):
    return sha[:7] if sha else ""


def resolve_sha(repo, ref):
    """Resolve owner/repo@ref to a full commit SHA via the gh CLI."""
    if not repo.count("/") == 1:
        die(f"repo must be 'owner/repo', got '{repo}'")
    sha = run(["gh", "api", f"repos/{repo}/commits/{ref}", "--jq", ".sha"])
    if not sha:
        die(f"could not resolve {repo}@{ref} to a commit SHA")
    return sha


def die(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def load(path):
    try:
        with open(path) as f:
            data = yaml.safe_load(f)
    except FileNotFoundError:
        return {"version": SCHEMA_VERSION, "skills": []}
    except yaml.YAMLError as e:
        die(f"could not parse {path}: {e}")
    if data is None:
        return {"version": SCHEMA_VERSION, "skills": []}
    if not isinstance(data, dict):
        die(f"{path}: top-level document must be a mapping")
    data.setdefault("version", SCHEMA_VERSION)
    data.setdefault("skills", [])
    if not isinstance(data["skills"], list):
        die(f"{path}: 'skills' must be a list")
    return data


def ordered_entry(entry):
    ordered = {}
    for key in KEY_ORDER:
        if key in entry and entry[key] not in (None, "", []):
            ordered[key] = entry[key]
    return ordered


def save(path, data):
    """Write the manifest deterministically: fixed key order, skills by name."""
    skills = sorted(data.get("skills", []), key=lambda e: e.get("name", ""))
    out = {
        "version": data.get("version", SCHEMA_VERSION),
        "skills": [ordered_entry(e) for e in skills],
    }
    with open(path, "w") as f:
        yaml.safe_dump(
            out,
            f,
            sort_keys=False,
            default_flow_style=False,
            allow_unicode=True,
        )


def find(data, name):
    for entry in data["skills"]:
        if entry.get("name") == name:
            return entry
    return None


def cmd_add(args):
    data = load(args.file)
    name = args.name
    path = args.path
    if not name:
        # last path segment if a path was given, else the repo name
        name = (path or args.repo).rstrip("/").rsplit("/", 1)[-1]
    if not path:
        path = f"skills/{name}"
    if find(data, name):
        die(f"an entry named '{name}' already exists (use 'update' to re-resolve)")

    sha = resolve_sha(args.repo, args.ref)
    entry = {
        "name": name,
        "repo": args.repo,
        "path": path,
        "ref": args.ref,
        "sha": sha,
        "updated": now_iso(),
    }
    if args.description:
        entry["description"] = args.description
    depends = parse_depends(args.depends)
    if depends:
        entry["depends"] = depends
    data["skills"].append(entry)
    save(args.file, data)
    print(f"added '{name}' — resolved {args.ref} → {short(sha)}")


def cmd_edit(args):
    data = load(args.file)
    entry = find(data, args.name)
    if not entry:
        die(f"no entry named '{args.name}'")
    if args.description is None and args.depends is None:
        die("specify --description and/or --depends")

    changed = False
    if args.description is not None:
        if args.description:
            entry["description"] = args.description
        else:
            entry.pop("description", None)
        changed = True
    if args.depends is not None:
        depends = parse_depends(args.depends)
        if depends:
            entry["depends"] = depends
        else:
            entry.pop("depends", None)
        changed = True

    if changed:
        entry["updated"] = now_iso()
        save(args.file, data)
        print(f"edited '{args.name}'")


def cmd_remove(args):
    data = load(args.file)
    if not find(data, args.name):
        die(f"no entry named '{args.name}'")
    data["skills"] = [e for e in data["skills"] if e.get("name") != args.name]
    save(args.file, data)
    print(f"removed '{args.name}'")


def cmd_list(args):
    data = load(args.file)
    skills = sorted(data["skills"], key=lambda e: e.get("name", ""))
    if args.json:
        print(json.dumps(skills, indent=2, ensure_ascii=False))
        return
    if not skills:
        print("(no skills tracked)")
        return
    rows = [("NAME", "REPO", "REF", "SHA")]
    rows += [
        (e.get("name", ""), e.get("repo", ""), e.get("ref", ""), short(e.get("sha", "")))
        for e in skills
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    for row in rows:
        print("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip())


def cmd_show(args):
    data = load(args.file)
    entry = find(data, args.name)
    if not entry:
        die(f"no entry named '{args.name}'")
    if args.json:
        print(json.dumps(ordered_entry(entry), indent=2, ensure_ascii=False))
        return
    for key in KEY_ORDER:
        if key in entry:
            print(f"{key + ':':13}{entry[key]}")


def cmd_update(args):
    data = load(args.file)
    if args.all:
        targets = list(data["skills"])
    elif args.name:
        entry = find(data, args.name)
        if not entry:
            die(f"no entry named '{args.name}'")
        targets = [entry]
    else:
        die("specify a name or --all")

    if not targets:
        print("(no skills to update)")
        return

    changed = False
    for entry in targets:
        old = entry.get("sha", "")
        new = resolve_sha(entry["repo"], entry["ref"])
        if new == old:
            print(f"{entry['name']}: unchanged ({short(old)})")
            continue
        entry["sha"] = new
        entry["updated"] = now_iso()
        changed = True
        print(f"{entry['name']}: {short(old)} → {short(new)}")

    if changed:
        save(args.file, data)


def find_dependency_cycle(graph):
    """DFS over {name: [depends...]}; returns a cycle path (list of names) or None."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {name: WHITE for name in graph}

    def visit(name, stack):
        color[name] = GRAY
        stack.append(name)
        for dep in graph.get(name, []):
            if dep not in graph:
                continue  # unknown ref already reported separately
            if color[dep] == GRAY:
                return stack[stack.index(dep):] + [dep]
            if color[dep] == WHITE:
                cycle = visit(dep, stack)
                if cycle:
                    return cycle
        stack.pop()
        color[name] = BLACK
        return None

    for name in graph:
        if color[name] == WHITE:
            cycle = visit(name, [])
            if cycle:
                return cycle
    return None


def cmd_validate(args):
    data = load(args.file)
    errors = []
    seen = set()
    names_all = {e.get("name") for e in data["skills"] if e.get("name")}
    for i, entry in enumerate(data["skills"]):
        label = entry.get("name") or f"#{i}"
        if not isinstance(entry, dict):
            errors.append(f"entry {label}: not a mapping")
            continue
        for field in REQUIRED_FIELDS:
            if not entry.get(field):
                errors.append(f"entry {label}: missing required field '{field}'")
        name = entry.get("name")
        if name:
            if name in seen:
                errors.append(f"entry {label}: duplicate name '{name}'")
            seen.add(name)
        repo = entry.get("repo", "")
        if repo and repo.count("/") != 1:
            errors.append(f"entry {label}: repo '{repo}' is not 'owner/repo'")
        sha = entry.get("sha", "")
        if sha and not (len(sha) == 40 and all(c in "0123456789abcdef" for c in sha.lower())):
            errors.append(f"entry {label}: sha '{sha}' is not a 40-char hex commit")

        depends = entry.get("depends")
        if depends is not None:
            if not isinstance(depends, list) or not all(isinstance(d, str) for d in depends):
                errors.append(f"entry {label}: 'depends' must be a list of strings")
            else:
                for dep in depends:
                    if name and dep == name:
                        errors.append(f"entry {label}: depends on itself")
                    elif dep not in names_all:
                        errors.append(f"entry {label}: depends on unknown skill '{dep}'")

    graph = {e.get("name"): e.get("depends") or [] for e in data["skills"] if e.get("name")}
    cycle = find_dependency_cycle(graph)
    if cycle:
        errors.append(f"circular dependency: {' -> '.join(cycle)}")

    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        print(f"\n{len(errors)} problem(s) found", file=sys.stderr)
        sys.exit(1)
    n = len(data["skills"])
    print(f"ok — {n} {'entry' if n == 1 else 'entries'} valid")


def build_parser():
    # Two parents so --file works both before and after the subcommand: the
    # subparsers' copy must use SUPPRESS, or its own default silently
    # clobbers a --file set on the top-level parser (argparse merges the
    # subparser's namespace over the top-level one, defaults included).
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--file", default=DEFAULT_FILE, help=f"manifest path (default: {DEFAULT_FILE})")

    common_sub = argparse.ArgumentParser(add_help=False)
    common_sub.add_argument("--file", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    parser = argparse.ArgumentParser(
        description="Manage the remote skill catalog (catalog.yaml)", parents=[common]
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", parents=[common_sub], help="resolve a ref to a SHA and append an entry")
    p_add.add_argument("repo", help="source GitHub repo (owner/repo)")
    p_add.add_argument("--path", help="skill subpath in the source repo (default: skills/<name>)")
    p_add.add_argument("--ref", default="main", help="branch/tag/ref to resolve (default: main)")
    p_add.add_argument("--name", help="local skill name (default: last path segment or repo name)")
    p_add.add_argument("--description", help="short human note")
    p_add.add_argument("--depends", help="comma-separated names of other catalog skills this one references")
    p_add.set_defaults(func=cmd_add)

    p_remove = sub.add_parser("remove", parents=[common_sub], help="delete an entry by name")
    p_remove.add_argument("name")
    p_remove.set_defaults(func=cmd_remove)

    p_list = sub.add_parser("list", parents=[common_sub], help="list all entries")
    p_list.add_argument("--json", action="store_true", help="machine-readable output")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", parents=[common_sub], help="show full details for one entry")
    p_show.add_argument("name")
    p_show.add_argument("--json", action="store_true", help="machine-readable output")
    p_show.set_defaults(func=cmd_show)

    p_update = sub.add_parser("update", parents=[common_sub], help="re-resolve a ref to the latest SHA")
    p_update.add_argument("name", nargs="?", help="entry to update")
    p_update.add_argument("--all", action="store_true", help="update every entry")
    p_update.set_defaults(func=cmd_update)

    p_edit = sub.add_parser("edit", parents=[common_sub], help="edit description/depends without touching the SHA")
    p_edit.add_argument("name")
    p_edit.add_argument("--description", help="short human note (pass '' to clear)")
    p_edit.add_argument(
        "--depends", help="comma-separated names of other catalog skills this one references (pass '' to clear)"
    )
    p_edit.set_defaults(func=cmd_edit)

    p_validate = sub.add_parser("validate", parents=[common_sub], help="schema-check the manifest")
    p_validate.set_defaults(func=cmd_validate)

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
