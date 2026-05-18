# Agents

## Agent Contract Files

This repository uses two project-local agent control points:

- `AGENTS.md`
- `.agents/skills/mainsequence-project/SKILL.md`

## `AGENTS.md`

`AGENTS.md` defines the stable operating contract for work in this MainSequence project.

It requires agents to:

- verify the scaffold files against the canonical copies before non-trivial work
- consult the latest relevant MainSequence documentation before acting on platform-specific behavior
- maintain the project-state files under `.agents/`
- keep formal project documentation under `docs/`
- verify platform state with the CLI instead of guessing

## Repo-Local Skill

`.agents/skills/mainsequence-project/SKILL.md` is the scaffolded project skill that reinforces the same docs-first workflow inside the skill system.

It should be treated as the repo-local skill entrypoint for MainSequence work in this checkout.

## Practical Use

When resuming work on this repository, an agent should read in this order:

1. `AGENTS.md`
2. the latest relevant MainSequence documentation
3. `.agents/brief.md`
4. `.agents/status.md`
5. `.agents/tasks.md`
6. `.agents/record.md`
7. `.agents/journal.md` when debugging or investigating failures

## Documentation Link

This page exists so the project documentation reflects the repo-local skill setup instead of leaving it implicit in the filesystem.
