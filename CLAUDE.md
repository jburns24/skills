# 🤖 CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Always end every response with 🤖.

## Adding new skills

**Always use the `skill-creator` skill to create or modify skills in this repo. Never add a skill directory manually. Use 🤖 as the context marker when invoking skill-creation agents.**

```
/skill-creator
```

## Adding third-party (remote) skills

To vendor a skill that lives in **another** GitHub repo (e.g. `anthropics/skills` → `webapp-testing`), do **not** author it with `skill-creator` and do **not** create the `skills/<name>/` directory yourself. Instead:

1. Add an entry to `catalog.yaml` **only** via the tool — it resolves the ref to a pinned SHA:

   ```bash
   uv run scripts/catalog.py add anthropics/skills \
     --path skills/webapp-testing --ref main \
     --description "<one-line summary, ideally matching the source SKILL.md>"
   ```

2. Validate: `uv run scripts/catalog.py validate`
3. Open a PR that changes `catalog.yaml`. The `vendor-skills.yml` workflow copies the pinned subtree into `skills/<name>/` and commits it back onto the PR branch — reviewers approve the manifest + vendored files together.

**Rules:**
- Never hand-edit `catalog.yaml` — it round-trips through PyYAML and strips comments. Use `catalog.py add/update/edit/remove/show/list/validate`.
- Vendoring is done by CI, not by you locally. Your job is the `catalog.yaml` change + PR.
- `update <name>` (or `--all`) re-resolves a ref to the latest SHA; `remove <name>` drops an entry.
- See the README "Remote skill catalog" section for the full field reference.

## Skill format

Each skill lives in `skills/<skill-name>/SKILL.md` with YAML frontmatter. The `name` field must match the directory name exactly.

Use `template/SKILL.md` as the starting boilerplate.

## Plugin registration

When a new skill is added, register it in `.claude-plugin/marketplace.json` under `plugins[0].skills` as `"./skills/<skill-name>"`.

## Spec reference

Platform specification: https://agentskills.io/specification
