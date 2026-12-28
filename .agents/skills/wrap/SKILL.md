---
name: wrap
description: Use when explicitly asked to wrap up repository changes into logical local Git commits, draft a pull request and provide the current branch push command. Do not trigger after ordinary implementation, on review-only requests or when only a PR description is requested.
---

# Wrap the current branch

Invoking wrap authorizes local staging and commits for all eligible changes in this repository, including pre-existing work, unless the user narrows scope. A preview or dry run stays read-only. Never push, open a PR, tag, publish or change branches as part of wrap.

## Inventory

1. From the repo root inspect `git status --short --branch --untracked-files=all`, `git branch --show-current`, `git remote`, recent commit subjects and the initial HEAD. Check for unresolved conflicts or an active merge, rebase, cherry-pick or revert. If any are present or HEAD is detached, stop before staging and explain what needs resolving.
2. Inspect both `git diff --cached` and `git diff` by path, plus new files. Match moves with their old paths. Respect intentional partial staging. If staged and working copies conflict, preserve both and ask about the affected content. Do not discard, stash, reset, amend, rewrite history or change Git identity.
3. Screen names and sizes before reading content. Exclude secrets, private data, transcripts, databases, recordings, exports, logs, dependency folders, build products and unexpected binaries. Never force-add ignored paths. Report exclusions without exposing sensitive content. If an unsafe item is already staged, isolate it from every commit or stop before committing.

## Commit by purpose

- Group by independently understandable change. Keep each behavior with its related tests, docs and parity updates. Separate independent fixes, features and tooling. Keep moves with the references they repair. Order dependencies first. Follow the repository's concise imperative commit style. One coherent change needs only one commit.
- Reuse applicable check results. Follow [focused checks](../../../docs/development.md#choose-a-check) only for uncovered changes. Do not rerun suites per commit. Do not invent test outcomes or change unrelated files to make checks pass.
- For each group stage only reviewed paths, including deletions, with `git add -A -- <paths>`. Quote paths for PowerShell and use literal pathspecs for special names. For mixed files, isolate reviewed hunks with a checked patch or interactive staging where available. Never stage an entire partially staged file by accident.
- Inspect `git diff --cached --stat`, the actual staged diff and `git diff --cached --check` before each commit. If other changes are already staged, commit only the intended staged group. For whole files, `git commit --only` reads the **working tree** so use it only when those paths exactly match the reviewed index. For overlapping hunks use a temporary index or leave ambiguous content untouched and report it.
- Commit locally with a meaningful subject and a short rationale when useful. Preserve human attribution. No AI credits, co-author trailers or generated-by footers. Respect hooks and signing settings. Verify each commit's actual paths and subject. On failure, inspect status, preserve successful commits and report blockers. Never skip hooks or include unexpected concurrent changes.

## Prepare the handoff

1. Recheck branch, status and new commits against the starting HEAD. List short hashes and subjects in order, plus remaining changes and reasons. If clean initially, skip staging and still prepare a branch handoff. Never create an empty commit.
2. Choose the PR base from the user's explicit target, established project target or the local remote default ref (for example `git symbolic-ref --short refs/remotes/origin/HEAD`). The branch's own upstream is usually the push destination, not the PR base. Inspect `git log --oneline BASE..HEAD` and `git diff --stat BASE...HEAD`, then relevant diffs. Include earlier branch work and exclude uncommitted files. If no reliable comparison exists, label the draft as covering only verified commits and state the missing base. Never invent changes.
3. Return a PR title and copy-ready Markdown description following the repository template if available. Otherwise summarize purpose, main changes, checks actually run and material gaps. Include Android compatibility, migrations or rollout notes only if relevant. Separate a failed or partial wrap from the PR text.
4. Finish with one copyable PowerShell push command for the actual current branch. Use the configured push remote and destination when unambiguous. Otherwise prefer the sole remote or origin for a new branch, e.g. `git push -u origin 'feature-name'`. Use actual safely quoted names, never placeholders or force flags. If the destination is missing, ambiguous or would update an unexpected branch, explain the issue instead of guessing. Display the command only.
