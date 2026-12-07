# Releasing

How a version of `exocortex-engine` goes from merged branches to a tag. Workspaces consume a
release by pinning the tag (see [Installing in a workspace](exo-project.md#installing-in-a-workspace));
how each workspace upgrades is that workspace's business, not this repository's.

## Why this order

- **macOS green is not Windows green.** The `tests` and `peripheral-deps` jobs run on native
  Windows. A path bug that passes every local run (a short 8.3 directory name that
  `fs.realpathSync` does not expand, fixed in 0.6.0 by `fs.realpathSync.native`) only shows up
  there. So the release candidate is pushed as an integration branch first, and `main` only
  ever fast-forwards to a commit whose CI is already green.
- **`main` moves by fast-forward only**, and the tag goes on the exact commit `main` points to.
  No merge commit is made on `main` during a release.
- **The tag comes last.** Workspaces pin tags, so a tag is the one thing that must never be
  moved or deleted once pushed. If anything is red, fix forward and cut the next patch version.

## Steps

`<X.Y.Z>` is the new version, `<OLD>` the current one.

1. **Integration branch.** Start from the current `origin/main` and merge the work in:

   ```sh
   git fetch origin
   git switch -c integ/v<X.Y.Z> origin/main
   git merge --no-ff <branch>          # once per branch; a fast-forward is fine for a single branch
   ```

2. **Bump the version.** Every occurrence of `<OLD>` becomes `<X.Y.Z>`: `pyproject.toml`,
   `src/exocortex_engine/__init__.py`, `plugins/exo/.claude-plugin/plugin.json`, the
   "required engine version" line of every `plugins/exo/commands/*.md` and
   `plugins/exo/skills/*/SKILL.md`, and the install example in `docs/exo-project.md`.
   Then check that nothing was missed (no output expected):

   ```sh
   git grep -n -F "<OLD>"
   ```

   Commit it as `chore: bump engine to <X.Y.Z>`.

3. **Local checks.**

   ```sh
   python -m unittest discover -s tests
   python tools/identifier_gate.py --redact history origin/main..HEAD
   ```

   The gate must report 0 hits. The pre-commit, commit-msg and pre-push hooks run the same gate,
   provided `core.hooksPath` is `.githooks`.

4. **Release notes.** Write them in English, in a file **outside the repository** (a
   `.release-notes-*.md` at the root is not ignored and would be easy to commit by accident).
   They become the tag message. Check them with the gate before use:

   ```sh
   python tools/identifier_gate.py --redact message <notes file>
   ```

5. **Push the integration branch and wait for CI.**

   ```sh
   git push -u origin integ/v<X.Y.Z>
   gh run watch                       # pick the run for integ/v<X.Y.Z>
   ```

   All jobs must succeed: `gate`, `tests` (ubuntu and windows, Python 3.10 and 3.12) and
   `peripheral-deps` (same matrix). A red Windows cell is a real failure, not flakiness, until
   shown otherwise.

6. **If anything is red:** fix on a branch off the integration branch, merge it in, push, and
   wait for CI again. Do not fast-forward `main` to a red commit, and do not tag one.

7. **Fast-forward `main`.**

   ```sh
   git push origin integ/v<X.Y.Z>:main
   ```

   This must be a fast-forward; if it is rejected, `main` moved since step 1: go back to step 1.

8. **Tag the same commit and push the tag.**

   ```sh
   git tag -a v<X.Y.Z> -F <notes file> integ/v<X.Y.Z>
   git push origin v<X.Y.Z>
   git ls-remote --heads --tags origin     # main and v<X.Y.Z>^{} must name the same commit
   ```

9. **Wait for the `main` and tag CI runs** to succeed as well.

10. **Clean up.** Delete the remote integration branch
    (`git push origin --delete integ/v<X.Y.Z>`), and delete merged local branches with
    `git branch -d` (not `-D`: `-d` refuses a branch that is not merged).

## After the tag

A workspace picks up the release by changing its pinned tag and updating the `exo` plugin in
every Claude Code configuration directory it uses; the steps are in
[Installing in a workspace](exo-project.md#installing-in-a-workspace). Anything a release asks
workspaces to verify by hand (for example a guard behaviour that CI cannot exercise) belongs in
the release notes.
