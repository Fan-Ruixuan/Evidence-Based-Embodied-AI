---
name: verifact-commit-push
description: Commit and push this repo in logical per-area commits through the local proxy. Use when the user says 提交并推送 or asks to commit, push, or 推送 this repo. Do not tag or release unless explicitly asked.
---

# Verifact Commit and Push

Land changes in `Evidence-Based-Embodied-AI` as reviewable commits, push them through the local proxy, and report the real remote state.

## Before staging

1. `git status --short` — list what is actually dirty.
2. Stage by path only. Never `git add -A` or `git add .`. Unrelated dirty files stay untouched and must be named in the final report. A file showing `M` with an empty diff is line-ending noise, not content — see "Line endings" below.
3. For code changes, run the gate and stop on any failure. Do not commit to fix it later.

```powershell
python -m unittest discover -s src/semantic_checker/tests -t src
python src/semantic_checker/scene_card.py validate --strict
python src/semantic_checker/scene_card.py gate
```

Docs-only changes still need the first command to pass, since docs quote real numbers.

## Split commits

- One logical boundary per commit: design doc, then implementation with its tests, then user-facing docs.
- Tests ship with the change they protect. Never split them into a follow-up commit.
- Prefix follows history: `docs:` for documentation, `feat:` for new capability, `fix:` for corrected behavior. Chinese summary after the prefix, for example `docs: 修正 README 链接与接口表述`.
- `git diff --cached --check` before every commit; fix whitespace errors instead of committing them.
- Never hand-edit `experiments/`. Those artifacts come from rerunning the generator; a manual edit is a data-integrity defect.

## Push

```powershell
git -c http.proxy=http://127.0.0.1:7897 push origin main
```

- The proxy flag is required. Without it the push can hang or fail.
- PowerShell 5 rejects `&&`. Chain with `; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }`.
- PowerShell renders git's stderr as `NativeCommandError`. That text is not a failure. The real result is `$LASTEXITCODE` and the `a..b  main -> main` line; report the revision range from it.

## Verify after push

```powershell
git rev-parse HEAD
git rev-parse origin/main
git status -sb
git tag --points-at HEAD
```

`HEAD` must equal `origin/main`. Report any remaining dirty files explicitly instead of calling the tree clean. An empty `git tag --points-at HEAD` is the expected default.

## Version policy

- Commit is not release. Create no tag and no Release unless the user asks for one in the current turn.
- Documentation, CI, README and CITATION changes are commit-only.
- The release bar, changelog discipline and data rules live in `CONTRIBUTING.md`. Read it rather than inventing a version number.
- User-visible changes accumulate under `[Unreleased]` in `CHANGELOG.md`. Do not promote it to a dated heading on your own.

## Line endings

- This repo runs `core.autocrlf=true` with no `.gitattributes`: the index stores LF, the worktree expects CRLF.
- A file that reports `M` while `git diff` prints nothing is usually LF in the worktree. Confirm with `git ls-files --eol`, then normalize the worktree copy to CRLF. Do not discard content, and do not "fix" it by committing a whole-file line-ending diff.
