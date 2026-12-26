# git-convoy

## Cross Repository Feature LifeCycle Management

`git-convoy` is a CLI that runs the [cross-repo feature manual](cross-repo-feature-manual.md) for you. It works in two modes — **Simple** (git only) or **Full** (git + GitHub via `gh`) — see below. Cycles 3 and 4 also need your tenant’s **publisher** (CodeArtifact) and **BOM** repos configured.

**Stay current across clones:** [workspace-sync-manual.md](workspace-sync-manual.md) — when to use `sync`, `sync develop`, `feature refresh`, and `ops refresh` (including while a feature is already open).

State lives in `.gitconvoy/state.json` at the workspace root. That directory is gitignored. It is local to your machine.

---

## Simple vs Full mode

| | **Simple** | **Full** |
| --- | --- | --- |
| **Requires** | `git` on `PATH` | `git` + [`gh`](https://cli.github.com/) logged in (or `GH_TOKEN`) |
| **Cycle 1 — push feature branch** | `feature push` | same |
| **Cycle 1 — open PRs** | `feature prs --no-gh` prints compare URLs; you open PRs in the browser | `feature prs` opens PRs and stores URLs on the feature sheet |
| **Cycle 1 — merge status** | `feature show` uses git (tip in `develop`, tree clean); dirty → `uncommitted` | `feature show` uses `gh` — accurate with squash merges |
| **Cycle 1 — approve PRs** | GitHub UI | `feature approve` (Full; uses the same `gh` connection) |
| **Cycles 3–4 — publish CI** | Watch Actions on each repo manually | `train verify` checks publish workflow status per participant (Full) |

**Simple mode** is enough for cycles 1–2 (features and local release trains). No GitHub token, no `gh` install.

**Full mode** is for release managers who live in GitHub: open and approve sibling PRs from the terminal, and confirm publish workflows succeeded after `tag-rc` / `train publish` before adopting. Full mode does **not** require an AWS profile — publish verification goes through GitHub Actions (the same path CI uses to reach CodeArtifact). That scales to trains with repos from many publishers: each repo’s workflow is on GitHub; AWS stays inside each publish job.

Cycles 1–2 never need CodeArtifact or a BOM. Full mode is optional there too — it only adds convenience.

### Setting up Full mode

1. **Install `gh`** — [cli.github.com](https://cli.github.com/) or `brew install gh` on macOS.

2. **Log in** (interactive, on your laptop):

   ```bash
   gh auth login
   ```

   Choose GitHub.com, HTTPS, and authenticate in the browser. Pick the account that can reach every org on your trains (e.g. `renglo/*` plus extension vendors).

3. **Verify**:

   ```bash
   gh auth status
   ```

   You should see `Logged in to github.com`. Optionally smoke-test a train repo:

   ```bash
   gh run list --repo renglo/renglo-lib --limit 3
   ```

4. **Non-interactive use** (agents, scripts, CI) — set a token `gh` will pick up:

   ```bash
   export GH_TOKEN=ghp_...   # or GITHUB_TOKEN
   ```

   Use a [fine-grained PAT](https://github.com/settings/tokens?type=beta) or classic PAT with access to every participant repo. Suggested scopes:

   | Scope | Used for |
   | ----- | -------- |
   | **Contents** (read) | clone metadata, tags |
   | **Pull requests** (read + write) | open PRs, approve (`feature approve`) |
   | **Actions** (read) | `train verify` — workflow conclusions after tag push |
   | **Metadata** (read) | always required on fine-grained tokens |

   For classic PATs, `repo` covers private repos (broader than ideal but common for release managers).

5. **Multi-org trains** — one login must see **all** participant repos (core, console, extensions, vendor orgs). If `gh run list --repo vendor/acme-ext` fails with “Not Found”, fix org membership or token scope before relying on Full mode.

6. **Force Simple behavior** even when `gh` is installed:

   ```bash
   git convoy feature prs --no-gh
   ```

Merge stays in GitHub (or your policy): Full mode approves and verifies CI; it does **not** merge PRs.

---

## Install

From a clone of this repository (or from a Renglo Installation that vendors it at `ops/git-convoy`):

```bash
cd git-convoy   # or: cd ops/git-convoy
./setup_venv.sh
source gitconvoy-venv/bin/activate
```

That creates `gitconvoy-venv`, installs the CLI in editable mode (plus dev deps for tests), and puts `git-convoy` on your `PATH` while the venv is active. Git then treats that binary as a subcommand, so `git convoy status` is the same as `git-convoy status`. `gitconvoy` is installed as a second name for the same program.

`git convoy --help` asks Git for a man page. Use `git-convoy --help` or `gitconvoy --help`.

For command sequences by topic (reduced README, no concepts):

```bash
git convoy help                    # quick reference, grouped by golden path
git convoy help feature            # cycle 1 process (+ related sync, hotfix refresh)
git convoy help train              # cycles 2–4 (+ bom)
git convoy help ops                # ship one ops repo, then optional develop review
git convoy help hotfix             # production emergency (+ bom, feature refresh)
git convoy help staging             # cycle 3 only; command and summary
git convoy --json help train
```

Or manually:

```bash
cd git-convoy   # or: cd ops/git-convoy
python3 -m venv gitconvoy-venv
source gitconvoy-venv/bin/activate
pip install --isolated --index-url https://pypi.org/simple -e ".[dev]"
```

Alternatively, install globally with pipx (no venv to activate):

```bash
pipx install --pip-args '--isolated --index-url https://pypi.org/simple' -e /path/to/git-convoy
```

You need `git` on `PATH`. For **Full mode**, install and log in to `gh` (see [Simple vs Full mode](#simple-vs-full-mode)).

---

## One-time setup (Cycle 1)

Run this once per workspace (root, or your own multi-repo folder):

```bash
cd /path/to/installation_root
git convoy init
```

That command:

- Discovers every git clone under the workspace, at any depth. A directory with its own `.git` is one repo; the walk does not enter that clone, hidden directories, `node_modules`, virtualenvs, or build output. The workspace directory itself is not a participant
- Unmarked clones are **product**. `role = "ops"` / `"bom"` / `"incubating"` / `"registry"` in the repo's `gitconvoy.toml` is what keeps a clone off feature sheets and trains. A renglo tree still displays the old kinds (`console`, `dev/*` as core, `extensions/*` as extension, `ops/*` as ops)
- Writes `.gitconvoy/state.json`
- Adds `.gitconvoy/` to the workspace `.gitignore`
- Writes `.cursor/skills/gitconvoy/SKILL.md` so Cursor agents know to call `git convoy`

Vendor or SDK clones that you do not own (and cannot mark with `gitconvoy.toml`) can be listed in local `.gitconvoy/state.json` under `ignore`. Discovery, `status`, `sync`, and adopt skip those clones, so a dirty vendor tree does not show up as workspace dirt. Entries match a repo id (`nrfxlib`), a relative path (`test/cmock`), or a directory prefix (`modules` skips every clone under `modules/`). `git convoy init` keeps an existing `ignore` list.

Add the field to the existing state file (keep the feature, train, and ops keys already there):

```json
"ignore": ["nrfxlib", "cmock", "modules"]
```

```bash
git convoy status
git convoy --json status
```

`--workspace` overrides discovery if you are not in the workspace root.

### Start of a work session (`git convoy sync`)

After a few days away, or in the middle of a feature: fetch every clone and bring latest commits into the branch you are already on. Clean repos update. Dirty repos and merge conflicts are listed with a next step. Re-run until the summary says every repo is synchronized. An open feature, ops sheet, hotfix, or train does not block the other repos.

On `develop`, product repos fast-forward `origin/develop` and merge the latest stable tag (or `origin/main`). When `main` does not exist, sync creates it at the `develop` tip and pushes it. Ops repos fast-forward `develop` and merge a stable tag only when `main` received a hotfix — raw `origin/main` is not merged. On `feature/*` and `ops/*`, that same integration line is merged into the current branch. `release/*` receives only `origin/release/<name>` — work that landed on `develop` after the cut stays off the train. `hotfix/*` and `main` receive `main`. BOM repos on `main` fast-forward `origin/main`.

```bash
git convoy sync
git convoy sync --no-push    # local only; do not push develop
```

Do not `git pull` on `main` to “get latest” for product work. `feature refresh` still merges `origin/develop` into the feature sheet only; `sync` covers every clone.

### Heal `develop` from `main` (any time)

When `develop` has fallen behind tagged `main` — for example a repo was not on the last train, or you added a new extension after publish — merge stable back into `develop` without requiring an idle workspace:

```bash
git convoy sync develop
git convoy sync develop --repos data,console
git convoy sync develop --no-push    # local merge only
```

For each product repo: fetch, create ``develop`` from ``main`` if it is missing, fast-forward local `main` **without checking it out**, check out `develop`, fast-forward `origin/develop`, merge the latest `v*` stable tag (or `origin/main` if none), push `origin/develop` when the remote exists. BOM repos stay on `main`. Continues past per-repo failures; re-run after resolving conflicts. Same logic used automatically by `feature prs`, `train tag-rc`, and `train publish` / `train mergeback`. Bare `git convoy sync` uses this when the repo is already on `develop`; on any other branch it merges that same line into the branch you are on.

No AWS, CodeArtifact, or BOM setup is required for Cycles 1–2.

---

## Four cycles

git-convoy is four cycles. They run at different times and they do not substitute for each other. **Stop when you have what you need** — you do not have to run all four.


| Cycle | What you move | What you get | Requires registry / BOM? |
| ----- | ------------- | ------------ | ------------------------ |
| **1. Daily feature work** | Code on `feature/<name>` → `develop` | Merged features on `develop` | No |
| **2. Release trains (local)** | `develop` → `release/<name>` branches; stabilize in git | A coherent release branch set, rc versions in git | No |
| **3. Staging adoption** | Pushed rc tags → registry; train → staging BOM | Packages in CodeArtifact; staging runs the train | Yes |
| **4. Production release** | Stable tags → registry; BOM → production | Production runs the stable train | Yes |

**Boundaries**

- **Cycle 2 → 3:** the first **`train tag-rc` that pushes** tags to origin. That triggers CI publish workflows. In **Simple** mode, watch GitHub Actions manually before adopting. In **Full** mode, run `train verify` (same `gh` connection as PRs).
- **Cycle 3 → 4:** **`train publish`** (stable registry) then **`bom --production`**. Production is never enabled by `bom` alone until you run the production path in cycle 4.

`train publish` in this tool means **stable packages in the registry** (git merge to `main` + stable tag + merge tagged `main` back to `develop` + CI). It is **not** the same as enabling production on the BOM — that is cycle 4.

**Hotfix** is a parallel path, not a fifth cycle. Use it when production is already on a stable train and you need a PATCH in one or more repos without waiting for the next cut. See [Hotfix](#hotfix--production-emergency).

---

## Cycle 1 — Daily feature work

At the beginning of cycle 1, run `git convoy sync` so every clean clone picks up other people’s merged features and hotfixes. Repos with uncommitted work are listed; commit or stash those, then re-run. Details: [Start of a work session](#start-of-a-work-session-git-convoy-sync).

```bash
git convoy sync
```

### 1. Start a feature

```bash
git convoy feature start blast-radius
```

Creates an empty feature sheet, sets it current, and checks out the integration branch (`develop`, or `main` when a repo has no `develop`) in every clean feature repo that does **not** already have `feature/blast-radius`.

If `feature/blast-radius` already exists locally or on origin (you created it yourself, another machine, or a previous `start`/`adopt`), `feature start` checks that branch out and adds the repo to the sheet **only when it has work**: uncommitted files on that branch, or commits not already in `develop`. Empty leftover branches (created and then emptied) are left off the sheet; a clean checkout is returned to `develop`. Dirty work already on `feature/blast-radius` is kept. Dirty work on another branch is skipped (the existing feature branch is left as-is). It does **not** create `feature/blast-radius` in repos that have no such branch yet — that is `feature adopt`.

Feature repos are every discovered clone whose role is product (the default when `gitconvoy.toml` is absent). In a renglo tree that is still `console/`, `dev/*`, `extensions/*`, and unmarked repos under `ops/` (`bootstrap`, `<tenant>-wl`, …). The same rule applies to clones in any other folder. **`*-bom` is not a feature repo** — BOM pins land via `git convoy bom` / `hotfix bom` on `main` (that push deploys). Operator tooling marked `role = "ops"` (`publisher`, `launcher`, `bom-helper`, `git-convoy`) is also excluded. Release trains still only cut product repos.

### 2. Implement

Edit code (or let an agent edit). Work happens on `develop`. That is expected.

### 3. Adopt changed repos

```bash
git convoy feature adopt
git convoy feature adopt --repos renglo-lib,renglo-api
```

Without `--repos`, every dirty product repo is adopted. With `--repos`, only the listed ids move onto `feature/<name>`; other dirty product repos stay on `develop` so you can start another feature and adopt them there. `feature commit`, `feature prs`, and `feature push` only touch repos on the sheet; other dirty clones do not block them.

For each adopted feature repo that is dirty, has local commits on its integration branch that are not on `origin/<integration>`, or already has `feature/<name>` with unique commits. Uncommitted files left on `main` are carried onto `develop` when `main` has no commits of its own, and the feature branch is created from that `develop`:

- Creates or checks out `feature/<name>`
- If you committed on `develop` (and did not push it), resets local `develop` to `origin/develop`
- Adds the repo to the feature sheet

Empty `feature/<name>` branches (no unique commits, clean tree) are not added. If they were already on the sheet, `adopt` drops them and checks out `develop`. Repos you did not touch are left alone.

### 4. Commit

Dirty work stays uncommitted until you say so. `feature prs` does not commit.

On a terminal, a colored diff (green add, red remove), then a double rule asking what changed in that repo. Large diffs are shown one page at a time (~terminal height); press Enter for the next page or `s` to skip the rest and continue. Empty body = header only. `.` reuses the previous body. `e` edits the header. Before each `git commit`: `This is going to commit to the repo. Continue? :` (`yes` / `no`). `no` skips that repo.

```bash
git convoy feature commit
```

Agents use the same JSON document twice: plan, fill `header` and each `body`, apply. `--json` without `--from` / `--header-only` is always a plan (never a prompt). Every dirty participant must be listed. Extra or missing ids refuse the whole batch before the first `git commit`.

```bash
git convoy --json feature commit
git convoy --json feature commit --from -          # stdin: filled plan
git convoy --json feature commit --from plan.json
git convoy --json feature commit --header "feat: …" --header-only
```

`--header` alone still prints a plan (header prefilled). `--diff` adds patches to the plan. Only participant repos on `feature/<name>` are committed (`git add -A`). Dirty product repos not on the sheet: run `feature adopt` first.

### 5. Open PRs

```bash
git convoy feature prs          # Full: opens PRs via gh
git convoy feature prs --no-gh  # Simple: compare URLs only
```

Pushes each participant branch (same as `feature push` in the [annex](#annex--optional-cycle-1-commands)). **Before opening PRs**, merges each participant’s latest stable tag (or `main`) into `develop` so hotfix tags and repos that sat out of the last train are absorbed — conflicts surface here, not on the train. With **Full** mode (`gh` logged in, no `--no-gh`), opens PRs onto `develop` and stores the URLs. In **Simple** mode, prints compare links for you to open in the browser.

### 6. Approve PRs (Full mode)

When every sibling PR is ready and CI is green, approve the whole set from the terminal:

```bash
git convoy feature approve
```

Uses the same `gh` login as `feature prs`. Merge only when **every** sibling PR is approved, in this order: `renglo-lib` → `renglo-api` → console and extensions. `git-convoy` does not merge — merge in GitHub (or your org’s policy) after approval.

In **Simple** mode, approve in the GitHub UI instead.

```bash
git convoy feature show
```

Each participant shows `committed`, `pending`, `uncommitted`, or `merged`. `committed` means the feature branch has commits not yet in `develop` and no PR yet — next step is usually `feature prs`. `uncommitted` means the feature branch has local changes that are not commits — the tip may still equal `develop`, so git would otherwise look merged. `pending` means a PR is open (or recorded on the sheet). When every participant is merged, status becomes `merged` (`N/N merged` in the header). **Full** mode uses `gh` (works with squash merges). **Simple** mode checks whether the feature branch tip is contained in `develop`, and only after the tree is clean.

### 7. Close the feature

After every PR is merged:

```bash
git convoy feature close
git convoy feature close console-whitelabel-v1 --yes
```

Checks out `develop`, pulls `origin/develop`, deletes local `feature/<name>`, and removes the feature sheet. Refuses if any participant is still `committed`, `pending`, or `uncommitted`. Pass `--remote` to delete `origin/feature/<name>` too. `--keep-branch` leaves local feature branches in place. `--json` requires `--yes`.

To throw away the sheet without touching git, run `feature abandon`. It does not delete branches or files.

When those PRs merge, the feature is on `develop`. Cycle 2 turns that `develop` into release branches.

### Annex — Optional Cycle 1 commands

These are useful but not on the golden path. Skip them until you need them.

#### Push the feature branch (no PRs)

End of day, or anytime you want the commits on GitHub without asking for review:

```bash
git convoy feature push
```

Pushes `feature/<name>` to `origin` for every participant. Does **not** open PRs. Uncommitted files stay local (commit first if you need them on the remote). `feature prs` also pushes; use `push` when the feature is not ready.

#### Switch to another feature

Commit or stash first. Then:

```bash
git convoy feature switch payload
```

Checks out `feature/payload` in that feature’s repos and `develop` everywhere else. Refuses if any product repo is dirty.

Come back with `git convoy feature switch blast-radius`.

#### Refresh from `develop`

```bash
git convoy feature refresh
```

Merges `origin/develop` into each participant. Stops if a conflict appears; you resolve it, then run refresh again.

#### Abandon (sheet only)

Drops the feature sheet. **Does not delete git branches or uncommitted files.** `--json` requires `--yes`.

```bash
git convoy feature abandon
git convoy feature abandon blast-radius --yes
```

You stay on `feature/<name>` with your files. `feature close`, `hotfix close`, and `train close` remove the branch after the work is merged.

---

## Cycle 2 — Release trains (local)

A **release train** is a coordinated cut of several repositories at the same moment. Features land on `develop` one at a time (cycle 1). Cycle 2 freezes whatever is on `develop` in each repo onto **`release/<name>`** and lets the release manager stabilize **in git only**.

Until you cut, merged features only exist on `develop`. Nothing is in a registry or a running system.

**This cycle is universal.** It does not need CodeArtifact, a BOM, or Full mode. You can repeat cut → fix → recut many times before you ever enter cycle 3.

### Naming a train

The name is yours. git-convoy does not parse it and does not require a date format. It becomes the branch `release/<name>` and the label on the train sheet.

Pick something unique and sortable. Common choices: `2026-W34`, `2026-08-21`, `q3-cutover`. Avoid a bare `week-34` (no year). The train name is **not** any package’s semver.

The examples below use `2026-W34`.

### Example — ACME, Friday of week 34

| Feature | Repos on the feature sheet | Friday afternoon |
| ------- | -------------------------- | ---------------- |
| **X** invoice rounding | `renglo-lib`, `breakdown` | Merged to `develop` |
| **Y** login timeout | `renglo-api`, `console` | Merged to `develop` |
| **Z** export CSV | `schd` | Still on `feature/export-csv` |

Nothing on `develop` for `schd` (Z has not merged). That repo sits this train out.

### 1. Cut the train

Before creating branches, check whether this cut would publish a tag another line already owns, share an rc series, or miss commits that are already on `main`:

```bash
git convoy train check
```

No train name. Same `--bump`, `--no-bump`, and `--repos` as `train cut`. It reads the integration branch and creates nothing. Exit status is non-zero when the cut would not be publishable. If another train already tagged that rc series and its `release/<train>` is already contained in `develop`, the plan skips to the next patch (`0.0.12` → `0.0.13rc1`). A release branch that is still ahead of `develop` is left alone: the check is not viable and `train cut` refuses, so this cut does not take the next patch while that train is still releasing.

```bash
git convoy train cut 2026-W34
```

`train cut` runs that check first and refuses before it creates any `release/` branch. A refusal here does not need `train unfold`.

For each product repo whose integration branch (`develop`, or `main` when there is no `develop`) is ahead of its last stable tag, creates `release/2026-W34`, bumps one **patch** (override with `--bump minor|major` or `--no-bump`), and writes rc versions (`1.2.4rc1` / `1.2.4-rc.1`). Repos without `pyproject.toml` or `package.json` are skipped automatically.

```bash
git convoy train cut 2026-W34 --repos renglo-lib,breakdown
```

### 2. Stabilize on the release branch

Fix bugs on `release/<name>`. Bugfixes only — no new features. Commit in each participant repo as usual (`git commit`). Merge fixes back to `develop` when appropriate so the next train does not lose them.

To add a product repo that was left off the cut (dirty work on `develop`/`main`, or a named clean repo), without bumping versions:

```bash
git convoy train adopt
git convoy train adopt --repos console,lab
```

Creates or checks out `release/<name>` from the current integration branch and adds the repo to the train sheet. Refuses dirty work on `feature/*` (or any other branch). Ignores ops and BOM.

To take a repo back off the train before `tag-rc`, without discarding work that landed on the release branch:

```bash
git convoy train unadopt --repos renglo-ops
```

Commits on `release/<train>` other than the automatic version bump are merged into `develop`. The version bump is left behind, the local release branch is deleted, and the repo drops off the sheet. Uncommitted files must be committed or stashed first. A copy of the release branch that was already pushed stays on `origin` until you delete it.

### When the train is no longer viable

`git convoy train show` tells you. A release manager does not need to know which other project moved. For each participant, the check looks at three things:

1. **The stable tag this train would publish is already taken**, and that tag does not point at this release branch. The sheet names the commit, its subject, and the branches that contain it (`origin/main`, `origin/release/<other>`), including the other train name when the subject or the branch says so.
2. **`main` has commits this release does not contain.** Publishing would merge this branch into that `main`.
3. **An rc tag for the same version points at someone else’s commit.** You are sharing the rc series with another line.

Any one of those means the train cannot continue. `train tag-rc`, `git convoy bom`, and `train publish` run this check first and refuse.

Keep the patches by turning the train into a feature. This does not merge `develop` into the release branch.

```bash
git convoy train unfold
git convoy feature refresh
# resolve conflicts, then feature refresh again
git convoy feature prs
```

`unfold` creates `feature/<train>` at the release tip, puts the version numbers back to `develop`, and retires the train sheet so publish cannot run. The release branches and existing rc tags stay. `feature prs` refuses until `feature refresh` has brought the integration branch into that feature. After the PRs merge, cut a new train. `tag-rc` starts at the next free patch when `vX.Y.Z` already exists.

Removing `renglo-ops` also puts the other packages back to the platform they declared before the cut. Cut stamps renglo-ops's next version into `[tool.renglo] platform` and `package.json` `renglo.platform`. Once renglo-ops leaves, those files on the repos that stay are committed back to the integration-branch value. A repo removed in the same command gets the same restore on `develop` when its release-branch work is merged.

Commit stabilize work through convoy — do not leave the tool to guess which repos are dirty:

```bash
git convoy train commit
git convoy train commit --header "fix: …" --header-only
```

`train tag-rc` still sets the rc version later. It **refuses** if any train participant is dirty and tells you to run `train commit`.

Repeat **`train cut`** only after **`train close`** if you need to abandon the cut entirely.

You can inspect the sheet at any time:

```bash
git convoy train show
```

To throw away a botched or abandoned cut:

```bash
git convoy train close
git convoy train close 2026-08-29 --yes
```

Deletes local `release/<name>` **only if every commit is already on develop or main**. Refuses if the tree is dirty or the branch has unique commits. Never `reset --hard` / `clean`. Pass `--remote` to delete `origin/release/<name>` too, and only after that same merge check on the origin tip. `--json` requires `--yes`.

### 3. Optional — git-only tags (stay in cycle 2)

If you want version tags and even a local merge to `main` **without** touching the registry:

```bash
git convoy train tag-rc --no-push
git convoy train publish --no-push
```

These update git and the train sheet locally (including merging tagged `main` into `develop`). They do **not** push tags or trigger CI. Use them when you never plan to run cycles 3–4.

### End of cycle 2

When the release branch set is ready, stop here — or continue to **cycle 3** to push rc tags, publish to CodeArtifact, and test on staging.

---

## Setup for cycles 3 and 4 (tenant)

Cycles 3 and 4 need infrastructure git-convoy does not configure. Do this once per installation (or extend it when a **new repo** joins the train).

Full detail: [`ops/publisher/README.md`](../publisher/README.md) and your `*-bom` repo README (example: `ops/example-bom/README.md`).

### A. Publisher stack (CodeArtifact + OIDC publish role)

Deploy the publisher CDK stack once in the publisher AWS account:

```bash
cd ops/publisher/cdk
# Edit publisher-config.json — see below
cdk deploy <publisher-name>-publisher --app "python app.py" --profile <aws-profile>
```

In `ops/publisher/cdk/publisher-config.json`:

- **`publisher_name`** — short id for this registry (e.g. `arbitium`). Drives stack name `<publisher-name>-publisher` and role `GitHubActionsPublishRole-<publisher-name>`.
- **`github_org`** — GitHub org **exactly as shown in URLs** (OIDC is case-sensitive: `Arbitium`, not `arbitium`).
- **`github_publish_repos`** — list every GitHub repo **by short name** that may publish when a tag is pushed (e.g. `claw`, `pes`, `console`, `example-wl`). Add a new name here whenever a new package repo joins the train, then **redeploy** the stack. Do not use `["*"]` unless you intentionally trust the whole org. The stack trusts both classic (`repo:org/name`) and GitHub's immutable (`repo:org@id/name@id`) OIDC subjects.
- **`reader_aws_accounts`** — AWS account IDs allowed to **read** from CodeArtifact (your tenant deploy account).

**Verify the stack is configured** (there is no `git convoy` command for this — use AWS; substitute your `publisher_name`):

```bash
aws cloudformation describe-stacks \
  --stack-name <publisher-name>-publisher \
  --profile <aws-profile> \
  --region <aws-region> \
  --query 'Stacks[0].{Status:StackStatus,Outputs:Outputs}' \
  --output json
```

Expect `CREATE_COMPLETE` or `UPDATE_COMPLETE`, and outputs such as `OidcPublishRoleArn`. If the stack is missing, deploy it first. `UPDATE_ROLLBACK_COMPLETE` means the last deploy failed — fix config and redeploy.

Then verify the live OIDC trust (org casing must match GitHub; immutable subjects need the `@*` patterns):

```bash
aws iam get-role \
  --role-name GitHubActionsPublishRole-<publisher-name> \
  --profile <aws-profile> \
  --query 'Role.AssumeRolePolicyDocument' \
  --output json
```

Look for both `repo:<github_org>/*:*` and `repo:<github_org>@*/*:*` under `token.actions.githubusercontent.com:sub`.

### B. Each train participant repo (GitHub)

For **every repo** on the train that publishes packages, on **that GitHub repo**:

**1. Publish workflow** (copy from `ops/publisher/workflows/`):

| Repo layout | Workflow file |
| ----------- | ------------- |
| Python only (`pyproject.toml` at root) | `publish-python.yml` → `.github/workflows/publish.yml` |
| npm only (`package.json` at root, e.g. `example-wl`) | `publish-npm.yml` → `.github/workflows/publish.yml` |
| Extension (`package/` and/or `ui/`) | `publish-extension.yml` → `.github/workflows/publish.yml` (skips a missing tree) |

Workflows run on **`v*` tag push** (what `train tag-rc` and `train publish` push).

**2. Repository variables** (Settings → Actions → Variables):

| Variable | Value |
| -------- | ----- |
| `AWS_PUBLISH_ROLE_ARN` | `OidcPublishRoleArn` from the publisher stack output |
| `PUBLISHER_NAME` | e.g. `renglo` |
| `AWS_REGION` | Region where the publisher stack was deployed |

**3. Confirm publish succeeded** after each `tag-rc` / `publish` push — GitHub Actions on that repo must succeed. git-convoy only pushes tags. In **Full** mode, `train verify` polls workflow conclusions via `gh`. In **Simple** mode, watch Actions manually. A failed publish workflow means the BOM must not assume that version exists.

Optional: pin by package in the BOM (`python` / `npm` sections) instead of cloning private git SHAs — see your BOM README for `@<tenant>/wl` and extension packages.

**Console** is special today: it is a Vite app deployed from a **git clone** (`repos.renglo/console`), not from CodeArtifact. Until console has a working tag-publish workflow, `bom` keeps **repos-only** pins and **removes** any stale `npm.@renglo/console` entry. A starter workflow lives at `console/.github/workflows/publish-npm.yml`; enabling it requires renaming the package to `@renglo/console`, adding `console` to `github_publish_repos`, redeploying the publisher stack, and setting the repo Actions variables above. After the first green `train verify`, `bom` will write the npm pin instead.

Do not leave `npm` pins in the BOM for packages that failed publish CI — deploy will try CodeArtifact and fail. In **Full** mode, `git convoy bom` runs `train verify` automatically and **self-heals**: failed publishes drop registry pins and fall back to `repos.*.commit` git SHAs. Use `--require-verify` when you want `bom` to **refuse** instead of self-heal (no BOM written until every publishable repo is green). Use `--no-verify` to skip gh and use the local workflow heuristic only (Simple-mode behavior).

### C. BOM repo (staging / production deploy)

Your tenant BOM repo (e.g. `ops/example-bom`) needs:

- `bom/vX.Y.Z.json` — system versions and pins
- `deploy_targets.yml` — which BOM file staging and production use (`production.enabled: false` until cycle 4); optional `registries:` list for foreign CodeArtifact publishers (same-account internal works with no list); optional `packages:` catalog is system membership (`bom` keeps only those python / npm / repo pins)
- GitHub Actions workflows that deploy when `bom/` or `deploy_targets.yml` changes on `main`
- CodeArtifact **read** access: publisher `reader_aws_accounts` must include the tenant account; tenant launcher `package_registry.domain_owners` lists each foreign publisher AWS account (omit / `[]` for internal-only)

git-convoy edits the BOM files locally; **you** commit and push the BOM repo so CI deploys.

---

## Cycle 3 — Staging adoption (registry + cloud test)

Cycle 3 starts when you push **rc** tags and write a staging BOM. Prerequisites: **Setup for cycles 3 and 4** (sections A–C).

### Golden path — Write a staging BOM

**1. Publish release candidates to the registry**

```bash
git convoy train tag-rc
```

For each train participant: merges latest stable/main into `develop` (catches hotfixes since the last rc), then candidate tag (`v1.2.4-rc.1`), push `release/<name>` and the tag. **CI publishes rc packages to CodeArtifact.** Develop sync failures are reported but tagging still proceeds — resolve conflicts during stabilization.

If a `v*` publish workflow exists only on the release branch, `tag-rc` commits that file onto `main` and `develop`, merges the `main` commit back into the release branch, and pushes `main` before the tag. GitHub does not start a tag workflow until the file is on the default branch. The previous rc tag stays; the new HEAD gets the next rc.

`tag-rc` will not reuse a `v*` tag that already exists locally or on origin (unless it already points at HEAD). It walks `rc.N` until it finds a free tag. If `vX.Y.Z` was already released, it starts at `vX.Y.Z+1-rc.1` instead of minting another `X.Y.Z-rc.N`.

Use `--no-push` to stay in cycle 2 (local tags only).

Before adopting, confirm publish CI:

```bash
git convoy train verify              # Full: check publish workflows now
git convoy train verify --wait       # poll until success or timeout
git convoy bom --bom ops/acme-bom  # Full: verify + self-heal (default)
git convoy bom --require-verify --bom ops/acme-bom   # strict: refuse if any publish failed
git convoy bom --no-verify --bom ops/acme-bom        # Simple: local heuristic only
```

`train verify` scans each repo’s `.github/workflows/` for files that trigger on **`v*` tag push** (same trigger publisher templates use). It does not guess a single workflow filename — `publish-python.yml`, `publish-extension.yml`, and `publish-npm.yml` all work. Repos with **no** tag-publish workflow (e.g. **console**, which deploys via git clone today) are **skipped**, not failed. If a repo has **multiple** tag-publish workflows, **all** must succeed.

### BOM pin strategy (Full mode, default)

When `gh` is logged in, **`bom` runs verify automatically** and picks pins per repo:

| Verify result | BOM pins |
| ------------- | -------- |
| **success** | `python` / `npm` registry versions; redundant `repos` SHAs removed |
| **skip** (git-clone participant) | `repos.*.commit` only — same as console today |
| **failure** (or pending / no tag) | **Self-heal:** clear registry pins, fall back to `repos.*.commit` |

CLI output lists the BOM files it wrote (hub, console, peers) with a pin summary. A **publish CI** line names which train repos succeeded vs are still pending (pending still gets heuristic registry pins unless you pass `--require-verify`).

**Simple mode** (no `gh`, or `--no-verify`): uses a local heuristic — workflow file present → registry pin; otherwise git SHA only. Optimistic; use Full mode for real trains.

`--require-verify` is the strict gate: `bom` **aborts** if any publishable repo is not green (no self-heal). Use before production when you refuse any git-clone fallbacks.

`bom` only writes **`python` / `npm` pins** for repos whose publish CI succeeded (or heuristic says they publish). Others get **`repos.*.commit` only**.

In **Simple** mode, watch Actions on each participant instead. If OIDC or publish failed, fix setup (section B) and re-tag. When `release/<name>` has new commits past the current rc tag, `tag-rc` bumps the rc suffix for that repo (e.g. `rc.1` → `rc.2`) and leaves unchanged repos on their existing rc.

**2. Write the staging BOM**

```bash
git convoy bom --bom ops/acme-bom
```

First `bom` for a train: new system version (patch bump), rc pins, staging pointed, `production.enabled: false`. CLI prints `(draft)`. Later `bom` runs for the **same train** refresh the same file — `(refresh)`.

**3. Deploy staging**

```bash
cd ops/acme-bom
git add bom/ deploy_targets.yml
git commit -m "Adopt release train (staging)"
git push origin HEAD
```

CI deploys **staging** from the new BOM.

**4. Test and iterate**

If staging fails, go back to **cycle 2** (fix on `release/<name>`), then **cycle 3** again:

```bash
git convoy train tag-rc
git convoy bom --bom ops/acme-bom
# commit and push BOM
```

Many attempts are fine. Train stays **`stabilizing`** until cycle 4’s `train publish`.

| When | Command | System version | Pins |
| ---- | ------- | -------------- | ---- |
| First `bom` after `tag-rc` | `git convoy bom` | New file (e.g. `v0.1.4` → `v0.1.5`) | rc from train |
| Later `bom`, same train | `git convoy bom` | **Same file** (refresh) | Updated from train sheet |

**End of cycle 3:** staging runs the train; production is unchanged (`production.enabled: false`). Stop here if you do not want production yet.

---

## Cycle 4 — Production release

Cycle 4 ships **stable** packages to the registry and enables production on the same BOM file staging already uses.

Prerequisites: cycle 3 complete and staging acceptable; setup sections A–C still apply.

### Golden path — Production

**1. Publish stable packages to the registry**

```bash
git convoy train publish
```

Drops rc suffix (`1.2.4rc1` → `1.2.4`), merges `release/<name>` into `main`, tags `v1.2.4`, pushes `main` and the tag, then runs **`train mergeback` automatically**: merge tagged `main` into `develop` for **every product repo** (train participants use the sheet’s stable tag; others use their latest stable tag or `main`) and push `develop`. Repos with no `develop` branch are left on `main`. **CI publishes stable packages.** Train status → **`published`** as soon as the stable tags exist, even if mergeback later fails.

The develop merge is what lets the next **`train cut`** see new work. Cut includes a repo only when its integration branch (`develop`, or `main` when there is no `develop`) is ahead of the last stable tag **and** that tag is an ancestor of the tip. If `develop` never receives the tagged `main`, the next cut reports nothing to ship even after you merge features.

If mergeback hits a conflict, a dirty `develop`, or a failed push, `train publish` still leaves the stable tags on `main` (and the train sheet `published`). Fix the failed repos and retry:

```bash
git convoy train mergeback
git convoy train mergeback 2026-08-30
```

Mergeback is idempotent: already-synced repos are skipped (`already`). A conflict aborts the merge so the repo is not left mid-merge. It continues past per-repo failures so the rest of the set can still sync. Re-run manually any time after publish to heal repos that were not on the train.

Again:

```bash
git convoy train verify
git convoy train verify --wait
```

In **Simple** mode, confirm publish workflows succeeded in GitHub before adopting.

**2. Enable production on the BOM**

Fast path (one command):

```bash
git convoy bom --production --bom ops/acme-bom
```

Refreshes **stable** pins in the current BOM file, sets `Production. Release <train>.`, and sets `production.enabled: true`. Refuses if the train is not **published** or pins are still rc. A repository with no `bom/v*.json` yet is not copied forward: the first manifest is `bom/v0.0.1.json`.

```bash
cd ops/acme-bom
git add bom/ deploy_targets.yml
git commit -m "Adopt production train"
git push origin HEAD
```

CI runs **staging deploy → smoke check → production deploy** in one workflow. Production is blocked if staging fails. Watch GitHub Actions (or failure notifications).

**3. Return to a neutral workspace**

Once production is up, the published train is finished. Do not `tag-rc` or `bom` it again. Clear the sheet and leftover `release/<name>` branches:

```bash
git convoy train close --yes
```

That unsets `current_train`, removes the train sheet, and checks participants out to `develop`/`main`. It does **not** unpublish packages or disable production. Pass `--remote` if `origin/release/<name>` is still present. The next ship starts with a new `train cut`.

#### Optional safe path

A manual staging check on **stable** pins before enabling production is recommended, not required:

1. `git convoy bom` — refresh stable pins; description `Staging. Release <train>.`
2. Commit and push — staging runs stable build
3. `git convoy bom --production` — enable production on the same file
4. Commit and push

---

## Ops — Operator tooling (parallel to features)

Use **`git convoy ops`** for operator tooling repos that must not ride product trains (`launcher`, `bom-helper`, `git-convoy`, `renglo-cli`, `publisher`, `bootstrap`, …).

**Membership**

1. Each ops repo commits `gitconvoy.toml` with `role = "ops"` plus a release policy (`version`, `publish`, `pin`). BOM repos use `role = "bom"`. A CodeArtifact publisher checkout uses `role = "registry"` (not a BOM, not ops CLI). Unmarked repos are **product**.
2. `git convoy init` writes local `.gitconvoy/ops.toml` from those markers (workspace-local, not versioned).
3. `git convoy bom` (and `hotfix bom`) defaults to the single repo listed under `[bom]` in that file. Pass `--bom PATH` only to override.

**Two paths**

| Path | Branch | PR target | When |
| ---- | ------ | --------- | ---- |
| **Daily ops work** | `ops/<name>` | `develop` | Tooling changes under review (same shape as features) |
| **Platform release** | `develop` → `main` | `develop` → `main` | Ship a versioned release of one ops repo (no sheet) |

`develop` is the neutral branch for day-to-day work. Ops work is independent of the current feature, train, or hotfix. `feature adopt` ignores dirty ops repos; `ops adopt` ignores dirty product repos.

You can also skip the sheet: checkout `develop`, branch `ops/my-change`, PR to `develop`, or commit directly to `develop` and push (legal but not ideal for review).

---

### Daily ops work — `ops/<name>` → `develop`

### 1. Start an ops sheet

```bash
git convoy ops start codeartifact-mosaic
```

Creates an empty ops sheet, sets it current, and checks out `develop` in every clean ops repo that does **not** already have `ops/codeartifact-mosaic`.

If `ops/<name>` already exists locally or on origin, `ops start` checks that branch out and adds the repo to the sheet **only when it has work** (dirty files or commits not in `develop`). Empty leftover branches are left off the sheet. It does **not** create `ops/<name>` in untouched repos — that is `ops adopt`.

**Brand-new ops repository** (empty GitHub repo, unborn `main`): `ops start` creates an **empty** Initial commit on `main`, branches `develop` from it, and pushes both when `origin` exists. Your files stay uncommitted. `ops start` then skips that repo as dirty. Next:

```bash
git convoy ops adopt
```

That is what puts the work on `ops/<name>`. Do not commit the tree onto `main` or `develop` first — that short-circuits the funnel.

### 2. Implement

Edit code in ops repos (`ops/launcher`, `ops/bom-helper`, …). Work may happen on `develop` before adopt — same as features.

### 3. Adopt changed ops repos

```bash
git convoy ops adopt
git convoy ops adopt --repos bom-helper,git-convoy   # force-include named repos
```

For each ops repo that is dirty, has local commits on `develop` not on `origin/develop`, or already has `ops/<name>` with unique commits:

- Creates or checks out `ops/<name>`
- If you committed on `develop` (and did not push), resets local `develop` to `origin/develop`
- Adds the repo to the ops sheet

Empty `ops/<name>` branches are dropped from the sheet. Product repos are never adopted onto an ops sheet.

### 4. Commit

```bash
git convoy ops commit
git convoy ops commit --header "fix: …" --header-only
```

Same commit UX as `feature commit` (interactive or `--json` plan). Only ops participants on `ops/<name>` are committed.

### 5. Open PRs

```bash
git convoy ops prs          # Full: opens PRs via gh
git convoy ops prs --no-gh  # Simple: compare URLs only
```

Merges `origin/develop` into each `ops/<name>` participant, pushes, then opens PRs onto **`develop`**. Merge order follows the same product ordering when several ops repos participate.

### 6. Approve PRs (Full mode)

```bash
git convoy ops approve
git convoy ops show
```

Approve the whole set when CI is green. Merge only when **every** sibling PR is approved. git-convoy does not merge — merge in GitHub.

`ops show` reports `committed`, `pending`, `uncommitted`, or `merged` per participant (same semantics as `feature show`).

### 7. Close the ops sheet

After every PR is merged to `develop`:

```bash
git convoy ops close
git convoy ops close codeartifact-mosaic --yes
```

Checks out `develop`, deletes local `ops/<name>`, and removes the ops sheet. No `main` → `develop` step — the PR merge already updated `develop`. Pass `--remote` to delete `origin/ops/<name>` too.

To drop the sheet without touching git: `git convoy ops abandon --yes`.

When those PRs merge, the change is on `develop`. That is not a release. `ops publish` is the train-publish step: it merges `develop` → `main` and tags. It does not open a second PR and it does not write `renglo.yaml`.

---

### Publish an ops package

`ops publish` is what you run after `ops prs` merges. No second GitHub PR. `renglo-ops` is not an ops repo: it rides the product feature and release train with the extensions it changed. `git convoy bom` then pins `platform` to that train's `renglo-ops` version. Other ops packages stay on `ops publish`, and that command does not write a tenant BOM.

```bash
git convoy ops prs
# approve and merge those PRs in GitHub (ops/NAME → develop)
git convoy ops publish
```

With a current ops sheet and no repo ids, publish walks the sheet and ships every participant whose policy is not `publish = "none"`. Name repos to ship just those: `git convoy ops publish git-convoy`.

It bumps on `develop` when the version still matches the last tag, merges `develop` into `main`, tags `vX.Y.Z`, and pushes. The tag push publishes wheels when `publish = "python-wheel"`. Repos with `publish = "none"` are skipped on a sheet run.

`ops *` never writes `renglo.yaml` or any `*-bom` file.

Each ops repo must declare `version`, `publish`, and `pin` in `gitconvoy.toml`.

#### Flags

| Flag | Default | Effect |
| ---- | ------- | ------ |
| `--bump patch\|minor\|major` | `patch` | Semver part to bump when develop still matches the last `v*` tag |
| `--verify` | off | After tagging, check the `v*` publish workflow (Full mode) |
| `--wait` | off | With `--verify`, poll until publish workflows finish |
| `--no-push` | off | Do not push `develop`, `main`, or tags |

#### Examples

```bash
# After the sheet PRs merge: publish every publishing repo on the sheet
git convoy ops publish

# One repo, no sheet required
git convoy ops publish git-convoy

# Minor bump, then merge to main and tag
git convoy ops publish git-convoy --bump minor

# Wait for the publish workflow after the tag
git convoy ops publish git-convoy --verify --wait
```

---

### Annex — Optional ops commands

#### Push the ops branch (no PRs)

```bash
git convoy ops push
```

Pushes `ops/<name>` to origin. Does not open PRs. Uncommitted files stay local.

#### Refresh from `develop`

```bash
git convoy ops refresh
```

Merges `origin/develop` into each `ops/<name>` participant.

#### Switch ops sheets

```bash
git convoy ops switch other-name
```

#### Abandon (sheet only)

```bash
git convoy ops abandon --yes
```

Drops the ops sheet. Does not delete branches or uncommitted files.

---

## Hotfix — Production emergency

**Hotfix** is a parallel path, not a fifth cycle. Use it when production is already on a stable train and you need a **PATCH** in one or more product repos **without** waiting for the next cut.

PRs go to **`main`**, not `develop`. After tags land, the patch is merged into **`develop`** and absorbed into local in-progress **`feature/*`** branches so every branch in process gets it.

Hotfix touches **product repos only** (repos with version files). Ops and BOM repos are out of scope for the hotfix sheet itself; BOM pins are updated separately via `hotfix bom`.

You must be on `main`, `develop`, or an existing `hotfix/<name>` when you start — not a dirty `feature/*`. git-convoy does **not** convert `feature/<name>` into a hotfix.

---

### 1. Start a hotfix

```bash
git convoy hotfix start fetch-file
git convoy hotfix start fetch-file --repos renglo-lib,renglo-api
```

For each participant:

- Branches `hotfix/<name>` from `main` (or picks up an existing `hotfix/<name>`)
- Bumps **PATCH** only in version files (`1.2.4` → `1.2.5`) and commits that bump on the hotfix branch

`hotfix start` discovers dirty product repos automatically. Pass `--repos` to name clean repos. If `hotfix/<name>` **already exists**, start checks it out, puts those repos on the sheet, and **does not bump PATCH again**.

### 2. Implement

Edit the fix on `hotfix/<name>` in each participant repo.

### 3. Commit

```bash
git convoy hotfix commit
git convoy hotfix commit --header "fix: …" --header-only
```

Same commit UX as `feature commit`. Only hotfix participants on `hotfix/<name>` are committed.

### 4. Push (optional)

```bash
git convoy hotfix push
```

Pushes `hotfix/<name>` to origin. Does not open PRs. Use before `hotfix prs` if you want a backup on GitHub.

### 5. Open PRs

```bash
git convoy hotfix prs          # Full: opens PRs via gh
git convoy hotfix prs --no-gh  # Simple: compare URLs only
```

Opens PRs onto **`main`**. Merge in order: `renglo-lib` → `renglo-api` → console and extensions (same order as features).

### 6. Approve and merge (GitHub)

```bash
git convoy hotfix show
```

Approve and merge every sibling PR in GitHub before publish. git-convoy does not merge.

### 7. Publish

```bash
git convoy hotfix publish
git convoy hotfix publish --no-push    # local tags and merges only
```

Refuses until each participant’s hotfix branch is on `main` (squash-safe: `main` already has the expected PATCH). Then, per repo:

- Tags `vX.Y.Z` on `main` and pushes tag + `main`
- Merges tagged `main` into `develop` and pushes `develop`
- Merges that `develop` into every **local** `feature/*`

Conflicts on feature branches are listed; resolve and run `git convoy feature refresh`.

### 8. Write the BOM (staging)

```bash
git convoy hotfix bom --bom ops/acme-bom
```

Drafts the next system PATCH, pins **only** the hotfix packages, and points **staging** — same role as `git convoy bom` after a train, but scoped to hotfix participants. Does **not** enable production.

```bash
cd ops/acme-bom && git add bom/ deploy_targets.yml && git commit -m "Hotfix (staging)" && git push
git convoy bom --production --bom ops/acme-bom    # when staging is acceptable
```

Commit and push the BOM yourself. git-convoy does not push `*-bom`.

When the hotfix is live in production, everyone else runs `git convoy sync develop` and `git convoy feature refresh` to pick up the patch locally.

---

### Annex — Optional hotfix commands

#### Abandon (sheet only)

```bash
git convoy hotfix abandon --yes
```

Drops the hotfix sheet. Does not delete branches or uncommitted files.

---

## Optional reading — BOM internals

You do not need these words to write a BOM. `bom` and `bom --production` run them for you.


| Word | What it changes | What it means |
| ---- | --------------- | ------------- |
| **Draft** | A new `bom/vX.Y.Z.json` | Copy the current BOM to a new system version. CLI: `(draft)`. |
| **Refresh** | Same `bom/vX.Y.Z.json` | Re-pin from the train sheet in place. CLI: `(refresh)`. |
| **Pin** | Entries inside that JSON | Exact package or repo SHA versions from the train. |
| **Point** | `deploy_targets.yml` | Which BOM file staging / production install. |

Manual primitives:

```bash
git convoy bom draft --from 1.4.0 --to 1.4.1 --bom ops/acme-bom
git convoy bom pin 1.4.1 renglo-lib 1.2.5 --bom ops/acme-bom
git convoy bom point 1.4.1 --bom ops/acme-bom
```

Pass `--train NAME` if the train you want is not current. Rollback: `bom point` at the previous system version, commit and push.

---

## Commands

| Command | Cycle | What it does |
| ------- | ----- | ------------ |
| `git convoy init` | 1 | State file, membership (`ops.toml`), gitignore, Cursor skill |
| `git convoy status` | * | Current feature, ops, train, hotfix, dirty repos |
| `git convoy sync` | * | Update every clean clone in place; report repos that still need a commit or conflict fix |
| `git convoy sync develop` | * | Merge stable/`main` into `develop` for **product** repos only (no idle check) |
| `git convoy feature start NAME` | 1 | Sheet; pick up existing `feature/NAME`; else checkout `develop` |
| `git convoy feature adopt [--repos …]` | 1 | Branch changed product repos onto `feature/NAME`; `--repos` limits which repos move |
| `git convoy feature abandon` | 1 | Drop the feature sheet (no branch or file deletes) |
| `git convoy feature commit` | 1 | Commit dirty participants |
| `git convoy feature push` | 1 | Push `feature/<name>` (no PRs) |
| `git convoy feature switch NAME` | 1 | Checkout that feature’s repos |
| `git convoy feature refresh` | 1 | Merge `origin/develop` into participants |
| `git convoy feature prs` | 1 | Push and open PRs (Full); `--no-gh` for compare URLs |
| `git convoy feature approve` | 1 | Approve sibling PRs (Full; requires `gh`) |
| `git convoy feature show [NAME]` | 1 | Feature sheet + merge status |
| `git convoy feature close` | 1 | After all PRs merged |
| `git convoy ops start NAME` | * | Ops sheet; pick up existing `ops/NAME`; else checkout integration |
| `git convoy ops adopt [--repos …]` | * | Branch changed **ops** repos onto `ops/NAME` (from develop or main); `--repos` force-includes |
| `git convoy ops abandon` | * | Drop the ops sheet (no branch or file deletes) |
| `git convoy ops commit` | * | Commit dirty ops participants |
| `git convoy ops push` | * | Push `ops/<name>` (no PRs) |
| `git convoy ops switch NAME` | * | Checkout that ops sheet's repos |
| `git convoy ops refresh` | * | Merge `origin/develop` into ops participants |
| `git convoy ops prs` | * | Merge `origin/develop`, push, open PRs into **develop** (Full); `--no-gh` for compare URLs |
| `git convoy ops approve` | * | Approve sibling PRs (Full) |
| `git convoy ops publish [REPO…]` | * | After `ops prs` merge: merge `develop`→`main` and tag (sheet default; does not write `renglo.yaml`) |
| `git convoy ops show [NAME]` | * | Ops sheet + merge status |
| `git convoy ops close` | * | After merge to develop: checkout develop; remove ops branches |
| `git convoy train check` | 2 | Before any train exists: report tag, rc, and main conflicts the next cut would hit; create no branches |
| `git convoy train cut NAME` | 2 | Cut `release/NAME` on changed repos; refuse first when that cut would not be publishable |
| `git convoy train adopt [--repos …]` | 2 | Late-join dirty (or named) product repos; no version bump |
| `git convoy train unadopt --repos …` | 2 | Remove repos from the train; merge their release-branch work into develop |
| `git convoy train commit` | 2 | Commit dirty train participants (same plan as feature/ops commit) |
| `git convoy train show [NAME]` | 2 | Train sheet, plus whether the aspirational tags, `main`, or the rc series still belong to this release |
| `git convoy train unfold` | 2 | Turn a train that can no longer be published into `feature/<train>`; then `feature refresh` and `feature prs` |
| `git convoy train close` | 2, 4 | Delete merged `release/<train>` branches only; refuse dirty or unique commits |
| `git convoy train tag-rc` | 3 | Sync develop from stable, push rc tags → registry (`--no-push` for cycle 2 only) |
| `git convoy train verify` | 3–4 | Tag-publish workflows via gh (skips git-clone-only repos; `--wait` to poll) |
| `git convoy bom check` | 3 | Compare the platform pin with package declarations; write nothing |
| `git convoy bom` | 3 | Staging BOM from `.gitconvoy/ops.toml` `[bom]` (or `*-bom` / `--bom`); `(draft)` or `(refresh)`. Warns on platform mismatches before writing |
| `git convoy bom --require-verify` | 3–4 | Strict: refuse writing the BOM when any publish workflow failed |
| `git convoy bom --no-verify` | 3–4 | Skip verify; local workflow heuristic only (Simple mode) |
| `git convoy train publish` | 4 | Stable tags → registry; then mergeback into `develop` |
| `git convoy train mergeback` | 4 | Retry develop sync for all product repos (participants + non-participants) |
| `git convoy bom --production` | 4 | Stable pins + `production.enabled: true` (same BOM default as `bom`) |
| `git convoy hotfix start NAME` | * | Branch or pick up `hotfix/<name>`; bump PATCH unless already bumped |
| `git convoy hotfix commit` | * | Commit dirty hotfix participants |
| `git convoy hotfix push` | * | Push `hotfix/<name>` (no PRs) |
| `git convoy hotfix prs` | * | PRs into **main** (Full); `--no-gh` for compare URLs |
| `git convoy hotfix publish` | * | Tag on `main`; merge into `develop`; absorb local `feature/*` |
| `git convoy hotfix bom` | * | Next BOM patch; pin only hotfix packages; staging only |
| `git convoy hotfix show [NAME]` | * | Sheet status, including whether the stable tag is in develop |
| `git convoy hotfix close` | * | After the patch is in develop: checkout develop, delete the hotfix branch, drop the sheet |
| `git convoy hotfix abandon` | * | Drop the hotfix sheet (no branch or file deletes) |
| `git convoy bom draft` | * | Copy BOM to new system version |
| `git convoy bom pin` | * | Set one package version |
| `git convoy bom point` | * | Aim staging or production at a BOM file |

Global flags: `--json`, `--workspace PATH`.

---

## For coding agents

Add `--json` to every command you need to read.

```bash
git convoy --json status
git convoy --json sync
git convoy --json feature show
git convoy --json train show
git convoy --json feature commit
git convoy --json feature push
git convoy --json bom --bom ops/<system>-bom              # cycle 3: staging
git convoy --json bom --production --bom ops/<system>-bom  # cycle 4: production
git convoy --json hotfix show
git convoy --json hotfix bom --bom ops/<system>-bom
```

Cycles 1–2 only: no `--bom`, no registry. Do not invent package pins. In cycle 3–4 with Full mode, `bom` verifies publish CI and self-heals failed repos to git SHAs. Use `--require-verify` when every publish must be green before writing the BOM.

`init` installs a Cursor skill (`.cursor/skills/gitconvoy/SKILL.md`). After time away: `git convoy --json sync` (clean repos update in place; re-run until `remaining` is 0). After editing code: `feature adopt`, then `feature commit`. Do not commit feature work on `develop`. Do not `git pull` on `main` to start product work.

---

## What this tool will not do

- **Merge** GitHub PRs (approve via `feature approve` in Full mode; merge stays in GitHub)
- Query CodeArtifact directly (Full mode checks **publish workflow** outcome via `gh`)
- Create a `feature/*` branch in every repo
- Push the BOM repo for you

In **Simple** mode, PR approval and publish verification stay manual in the GitHub UI. Process authority: [cross-repo-feature-manual.md](cross-repo-feature-manual.md).
