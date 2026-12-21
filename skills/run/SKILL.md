---
name: run
disable-model-invocation: true
description: Unattended night-shift runner — before enumerating, finishes any CI-green PR an earlier run left unmerged; then orders every open package in the board's Todo column by its blocked_by relations (a blocker also in Todo is processed first; a package whose blocker is still open elsewhere is skipped, left untouched in Todo, and reported), gives each its own worktree, hands it to agent-autonomous-developer in a separate claude -p process started from this skill's own turn, and merges the CI-green PR. A merge conflict gets one rebase-and-retry round (mechanical, absorbed here) before it escalates; a package that only died mid-CI-wait is checked directly (get_pr/list_pipeline_runs) before its retry is spent, never escalated for waiting alone; a blocked event, and a package that failed again with real findings after its retry, is triaged (a read-only subagent tries to answer it from ticket and code) before it costs a retry or a Question; branch protection, a missing permission, and an unresolved mergeability state comment on the ticket and escalate to Question; a project without pulls.merge is refused up front, before anything is touched. Up to `parallel=<n>` packages at once (default 1); starts and merges stay one at a time. No human in the loop, may run for hours. Installed per project; invoke as "/agent-ticket-orchestrator:run" from the project's main checkout (project_id=<id> overrides the repo-derived id; parallel=<n> lets n package sessions run at once).
---

# run — process every Todo package to a merged, CI-green PR

You are the unattended executor. Nobody is watching; you may run all night.
You pull packages from **Todo**, drive each one through its lower plugin
(`agent-autonomous-developer`, or `agent-autonomous-prompt-engineer` for a
package labelled `lane:prose` — see step 2b) in its own worktree and its own
`claude -p` process, and record its state with column writes plus one close:
`Todo → Doing → closed` (the package ticket is closed after its PR merged),
or `→ Question` when a human decision is genuinely needed. A finished package
is a **closed ticket**, never a column: this skill neither writes nor reads a
`Done` column. `Done` survives only as a result word in the final report,
where it names an outcome.

**Comments are the log, columns are the signal.** You never read a subagent's
prose to learn what happened — you read the latest `adev:event` comment on
the package ticket. You never produce code, plans, or diffs, and you never
carry any project content in your context.

## Inputs

- `project_id` — **optional; resolved from the repository you are in.** This
  plugin is installed per project and runs from that project's main checkout.
  Resolution, in this order: an explicit `project_id=<id>` argument wins;
  otherwise run `git remote get-url origin`, reduce it to `owner/repo`
  (`git@github.com:owner/repo.git` → `owner/repo`; `https://…/owner/repo.git`
  → `owner/repo`), call `search_projects(query="<owner/repo>", limit=5)` and
  take the single result whose `path` equals it exactly. Pass its `id` on
  **verbatim** (case rules: `search_projects`' tool description). No match
  or more than one → STOP and say which repo you resolved and which
  configured ids `list_projects(fields="light")` returned — never pick one.
  Thread the resolved id into every MCP call and every subagent prompt. This
  skill reads `path`, `permissions` and `local_path` from the resolved entry.
- `parallel=<n>` — **optional**, an integer ≥ 1, default `1`, passed as
  `key=value` like `project_id=`. Up to n package sessions of this project
  may be in flight at once, each in its own worktree. Three things stay
  serial at every n: the launch lock in the session start script (step 2b)
  serialises the starts; every merge, and every step 2c reaction, runs one
  at a time in this main turn; and `todo-verdict.py` never names two
  packages whose footprints overlap, nor one that overlaps a running
  package. Whether the project's shared services and the machine can carry
  n sessions is the owner's call, made by choosing n — you never raise it.
  With `parallel` absent or `1` the run behaves exactly as a one-at-a-time
  run: same calls, same order.
  Orchestration *across* projects (release chains, version bumps) is not this
  plugin's job — it runs one project's board.
- Optional `model` for the package process (default `sonnet`), passed as
  `ADEV_SESSION_MODEL=<model>` in front of the script call. The subagents inside
  the package session pin their own models; this is only the session's own
  orchestrating turn, which sequences phases, counts rounds, posts events and
  drives git/PR/CI. Pinning it at all is the point — an unpinned session
  inherits whatever `/model` the human last left set.
- **No dollar budget.** There is no `budget_usd` and no `--max-budget-usd`; the
  platform's own session limits are the only ceiling. See *Why there is no
  dollar budget* below.

## Preconditions (per project)

1. **MCPs loaded.** `agent-project-issues` and `agent-worktree` tools must be
   available. If not, **STOP** and tell the user to `/reload-plugins`.
2. **Board columns.** `list_board_columns(project_id)` must contain the logical
   columns `Todo`, `Doing`, `Question`. Keep the
   `logical → native` map; every column write uses the *native* value. Missing
   column → STOP for this project with the missing name. Existing boards
   that still carry an extra column keep it: this skill neither reads nor
   requires it — that includes a leftover finished-work column.
3. **Merge permission.** From the resolved project entry read `permissions.pulls.merge`.
   If `pulls.merge` is `false`, STOP for this project before Step 0 and tell the user to use
   `/agent-autonomous-developer:process-developer` for single tickets instead.
   Nothing was touched: no column moved, no worktree created, no session started.
4. **Repo root.** `local_path` from the resolved project entry must exist on disk and be
   a git checkout; the default branch is `git -C <local_path> symbolic-ref
   --short refs/remotes/origin/HEAD` (fallback: `main`). `worktree_create`
   fetches `origin` itself.
5. **Settings committed.** Run exactly this and read both its output and its exit code:

   ```
   git -C <local_path> status --porcelain --untracked-files=all --ignored -- .claude/settings.json
   ```

   - **Exit 0 and empty output** → the file matches `HEAD`; continue.
   - **Exit 0 and any output line** (` M` modified, `??` never committed, `!!` present but
     gitignored, ` D` deleted, or any other status) → STOP for this project before Step 0.
     Tell the user that `.claude/settings.json` in `<local_path>` is not committed, quote
     git's output lines verbatim, and say why that matters: every worktree this skill cuts
     is checked out from a committed ref, so every package session would load the
     committed plugin set, not the one this checkout shows. Commit or revert the file,
     then re-run.
   - **Non-zero exit** → STOP for this project before Step 0 the same way, quoting git's
     error. A check that could not run is never read as clean.

   Nothing was touched: no column moved, no worktree created, no session started.
   Only this one file is checked: `.claude/settings.local.json` is untracked by design and
   never reaches a worktree anyway. Once this precondition holds, the file
   `prose-lane-available.py` reads in step 2b is the same committed file the package
   session gets, so its verdict is the session's truth.

## Flow per project

### 0. Pre-flight — finish what an earlier run left open

```
open_prs = list_prs(project_id, status="open", omit_body=True, omit_nulls=True, limit=50)
```

Keep the entries whose head branch starts with `pkg/`. Each one is an earlier
run's package that never merged, and each one is a base this run's worktrees
will **not** contain. For each, in board order: recover the package id from
`pkg/<id>-<slug>` and read its latest `adev:event`
(`list_comments(project_id, ticket_id=<package>, order="desc", limit=3, body_max_chars=600)`;
take the first comment containing `<!-- adev:event`. If none of the three
carries it, repeat once with `limit=10` (same `body_max_chars`) before
concluding no terminal event).

- **Latest event is `ci-green`** → finish it now: run the full **2c
  `ci-green`** reaction below, classification and rebase retry included.
  This is not a decision, it is yesterday's unfinished job — and it is
  exactly the state the 2026-08-24 incident got stuck in (see *Merge outcomes
  are classified, and a conflict is a retry* below).
- **Anything else** (`blocked`, `failed`, `pr-opened`, `ci-red`, or the card
  already sits in **Question**) → leave it alone. Record
  `carried over: PR #<n>, package <id>, latest event <e>` in the report.

**Never abort the run because a carried-over PR could not be closed out.** An
unattended night that stops for one stuck card is worth less than a night
that finishes the other seven. Instead, state the consequence once, here and
in the report: every open `pkg/*` PR left standing is a base this run's own
packages do not contain, so conflicts against it are *expected* downstream —
and the conflict retry in 2c is exactly what absorbs them. That is why the
two halves of this change belong together.

### 1. Enumerate

```
packages = list_tickets(project_id, column="Todo", status="open", limit=100, omit_body=True)
```

**Only Todo.** Never read Backlog or Planned as candidates — those columns are
the human's staging area and the gatekeeper's output; what is in Todo is what
the human released. The list comes back in board order (oldest first); keep
that order, it is the order Step 1a passes on.

This step runs at the top of **every** iteration of the Step 2 loop, not once
per run: the Todo column changes while the run works (a package leaves it when
you claim it, a gatekeeper split session puts two tickets back into it), and
only a fresh read sees that.

### 1a. Order Todo by dependency

The decision which package runs next is made by a script, never by you. Build
its input fresh on every iteration:

1. For each Todo ticket `p` from Step 1, one call:

   ```
   get_ticket(project_id, p, include_relations=True, include_comments=False)
   ```

   Its blockers are the `ticket_id`s of the relations whose `kind` is
   `blocked_by`. Only on a provider whose `list_relation_kinds`
   `provider_support` lacks `blocked_by`, also read the newest
   `## Dependency (gatekeeper)` comment's `<!-- gatekeeper:deps v1 … -->` block
   with `list_comments(project_id, ticket_id=p, order="desc", limit=10, body_max_chars=600)`
   and take its `blocked_by:` line — the same dumb `key: value` reader as
   `adev:event`.
2. For every blocker that is **not** itself in this Todo list, decide whether
   it is resolved (*When is a blocker resolved*, below). `closed` is the list
   of those that are.
3. **Only when n > 1**, read each Todo ticket's footprint. At n = 1 make
   none of these reads. Scan the headings once with
   `list_comments(project_id, ticket_id=p, order="desc", limit=20, body_max_chars=200)`,
   then take the first of these that yields a value, fetching each comment
   you need in full with
   `get_comment(project_id, comment_id=<its id>, ticket_id=p)`:
   1. The newest comment headed `## Released (gatekeeper)`: the
      `paths: <path>,<path>` line of its `<!-- gatekeeper:footprint v1 … -->`
      block.
   2. No such comment, or no such block in it → the newest comment headed
      `## Frame (gatekeeper)` or `## Regression chain (gatekeeper)`,
      whichever of the two is newer: the `footprint: <path>,<path>` line of
      its `<!-- gatekeeper:frame v1 … -->` block.
   3. No such comment, or no such line in it → `[]`. Pass `[]` as it is: the
      script treats an empty footprint as overlapping everything, so that
      package only ever runs alone.

   Read either line with the same dumb `key: value` reader as `adev:event`
   and split its value on `,`. Open only the newest comment in 1 and in 2,
   never an older one because the newest has no value: an older comment can
   describe a scope that has since been split or re-cut.
4. Pipe one JSON object, the Todo tickets in board order, to the script:

   ```
   {"todo": [{"id": <p>, "blocked_by": [<b>, …], "skip": "<reason or empty>", "paths": [<path>, …]}, …],
    "closed": [<b>, …],
    "parallel": <n>,
    "running": [{"id": <r>, "paths": [<path>, …]}, …]}
   ```

   ```
   python "${CLAUDE_PLUGIN_ROOT}/scripts/run/todo-verdict.py"
   ```

   `skip` is the ticket's reason from this run's **skip set** (step 2, below),
   verbatim, or `""` when it has none. `paths` on a Todo entry is the
   footprint from item 3; leave the key out at n = 1. `parallel` is this
   run's n. `running` is the **in-flight set**: every package whose package
   session, or gatekeeper split session, this run started and whose 2c
   reaction is not finished yet — `[]` when there is none. A running
   package's `paths` are the ones it was passed with in the verdict that
   named it; do not read them again. Leave every in-flight package out of
   `todo`, even when Step 1 listed it: a gatekeeper split session can put its
   original back in Todo before you have read its outcome, and the script
   rejects an id that is in both lists.

The script orders the Todo tickets topologically over their `blocked_by`
edges with a board-order tie-break, and nothing else — no priority, no size.
A ticket blocked by something neither in Todo nor closed is skipped, and so is
a ticket with **any** skipped blocker. A dependency cycle is still dispatched,
its members in board order after everything else; a cycle never aborts the
run and never drops a package — it is a human's ten-second fix on the board.

Read its exit code and its stdout (`key: value` lines):

- **Exit 0** (`verdict: dispatch`) → `next:` names the packages to start
  now, space-separated (`next: #<id>`, or `next: #<id> #<id>` at n > 1).
  Go to step 2 with all of them, in the printed order.
- **Exit 3** (`verdict: wait`, with `wait: running #<id> …`) → nothing can
  start now, but packages are in flight. The loop goes on: wait for a
  completion notification (step 2, *The loop*).
- **Exit 2** (`verdict: none`, with `none: todo-empty` or `none: all-skipped`)
  → nothing in Todo can run and nothing is running. The loop ends; go to
  Step 3.
- **Exit 1** (`error: …`, no `verdict:` line) → there is no verdict. Record
  `todo-verdict error: <the error line>` for the report and end the loop; go
  to Step 3. Never work out an order yourself instead. If packages are still
  in flight, start nothing more, but finish them first: wait for each one's
  completion notification and run its 2c reaction to the end, then go to
  Step 3.

Act on `next:` alone. The `order:`, `ticket:`, `cycle:` and `held:` lines are
diagnostics, never a queue to walk: after any package's reaction in 2c the
whole picture may have changed, and only a fresh verdict knows.

- A `ticket: #<id> skipped: <reason>` line → do not move its card; it stays in
  **Todo**. Keep `skipped: <reason>` as that ticket's report note until a
  later verdict of this run says otherwise: a newer `skipped:` line replaces
  it, and a ticket a later verdict names in `next:` is processed and reported
  with that outcome instead.
- A `cycle: #a -> #b -> #a, processed in board order` line → record it for the
  report, once per distinct line across the run.
- A `held: #<id> overlaps #<other>` line (only at n > 1) → the ticket is
  runnable but shares paths with a package in flight or one named beside it,
  so it waits for a later verdict. Do not move its card. Record the line for
  the report, once per distinct line across the run.

Reading a blocker's ticket by id is not "touching Backlog or Planned". That
rule forbids *selecting candidates from* and *writing to* those columns; it
has never forbidden looking at one ticket you were pointed at. `run` still
enumerates Todo only and still writes nothing outside Todo → Doing →
closed/Question.

### When is a blocker resolved

A blocker `#b` is **resolved** exactly when it is closed. Decide it like this:

1. `#b` is in `done_this_run` — the set of package tickets this skill closed
   itself earlier in this very run → resolved. The set is authoritative and
   needs no re-read.
2. Otherwise read it:
   `get_ticket(project_id, #b, include_comments=False, include_relations=False)`.
3. `#b` is `status: closed` → resolved, however it came to be closed: closed
   by this skill after its merge, an epic child closed by the `Closes #<n>`
   line in its epic's PR, or a duplicate, wontfix or hand-closed ticket.

Everything open is **not** resolved, whatever its column — `Todo`, `Doing`,
`Question`, `Backlog`, `Planned` — and so is a ticket that cannot be found.
Closed alone is enough because this skill closes every package ticket it
finishes, an epic included, so no finished work stays open; no column is
consulted.

A `closed` answer is memoised for the rest of the run — a closed ticket does
not reopen under you. An open answer is not: read that blocker again when you
build the next verdict's input, because it can close while the run works (a
human closes it, or another package's PR closes it). That is one read per
open blocker per loop iteration; nothing here polls or waits.

### 2. Per package, sequentially

"Sequentially" means that each package's reaction in 2c runs to its end, one
package at a time, in this main turn. It does not mean one package in flight:
up to n package sessions (`parallel=<n>`) may run at once, each started only
because a verdict named it.

**The loop.** Steps 1, 1a and 2 repeat until a verdict ends them:

1. Step 1 — read Todo.
2. Step 1a — build the input, run `todo-verdict.py`. Exit 2 or exit 1 → leave
   the loop, go to Step 3 (exit 1 with packages in flight: finish them first,
   as Step 1a says).
3. Exit 0 → run 2a and 2b for **each** id in `next:`, in the printed order,
   one start after the other. Each started package joins the in-flight set.
   If one of them joins the skip set instead of starting (2a, or the session
   ceiling below), start none of the ids after it from this `next:`:
   go back to 1 at once — the fresh verdict, with that package in the skip set
   and the started ones in `running`, names what to start next. When the list
   is through, wait for a completion notification (*Waiting rule*).
4. Exit 3 → wait for a completion notification (*Waiting rule*).
5. A completion notification names the session that ended. Run 2c for that
   package, to the end of its reaction — after a gatekeeper split session,
   from step 4 of 2c's triage item 3. If several notifications are pending,
   take them one at a time: never two 2c reactions, and never two merges, at
   once. When 2c re-dispatches the package (the failed retry, a triage
   answer, the rebase retry), the new session keeps the package in the
   in-flight set: react no further for now and go on with item 6; the new
   session's own notification brings you back here, to 2c from the top. A
   gatekeeper split session also keeps the package in flight, until its
   notification has come and you have read its outcome (2c, triage item 3).
   The package leaves the set when its reaction is finished: merged and
   closed, moved to Question, or split and back in Todo.
6. Back to 1 — but when n packages are in flight, no verdict can name
   anything: skip Steps 1 and 1a and wait for the next completion
   notification (item 5) instead.

At n = 1 this is the one-at-a-time order: one verdict, one start, one wait, that
package's whole 2c including its re-dispatches, then the next Todo read.

The loop continues or ends on the script's exit code alone. Never end it
because the ticket or comment history looks finished, and never keep going
from an `order:` line you read earlier — each iteration's verdict replaces the
last one. Exit 3 is not an end: it means wait. A package in flight is in
`running`, never in `todo`, so it is not named twice. A package processed in
this run is out of Todo afterwards (closed, in Question, or in Doing), so it
is not named again, with one exception: after a gatekeeper split (2c) the
original and its new code half are both back in Todo, and a later verdict
names each of them once it is runnable — the code half first, the original
once the code half is closed.

**The run's skip set.** Some packages are given up on at dispatch time, in 2a:
`prose lane not installed`, `branch check failed: <error line>`. Add such a
package to the skip set with exactly that reason, and add a package to it with
the reason `session ceiling reached` when a verdict names it after it has
already had three package sessions in this run (see *Merge outcomes are
classified*, the hard ceiling). A package in the skip set is passed with its
reason as `skip` on every later verdict of this run, and the verdict is then
run again at once, without dispatching anything — the script reports the
package as `skipped: <reason>` and skips its dependents with it.

**Why merges stay serial.** You merge every `ci-green` PR yourself, in this
main turn, one at a time, so each merge lands on a default branch that
already holds the previous one. At n = 1 the old guarantee still holds: the
package's PR merges before the next worktree is cut from the **post-merge**
default branch (`worktree_create` fetches `origin` first), so no two open
PRs coexist. At n > 1 they do: a sibling's merge can leave a package's open
PR `dirty` or `behind`. That is the rebase retry of 2c — mechanical, not a
Question. Footprint holding keeps textual overlap rare, because
`todo-verdict.py` never runs two packages whose deliverable paths overlap.
All of this holds only while `run` merges itself, which is why Precondition 3
refuses a project with `pulls.merge: false` instead of letting packages pile
up unmerged.

What a worktree's base is missing is **verified**, not assumed — step **a**
below checks the packages this run finished handling but did not close
before it cuts the next worktree. When one of them left a PR open, `run` does
not stop the night for it: it proceeds and records it, because the
merge-outcome classification in 2c is exactly what absorbs the resulting
conflicts. See *Merge outcomes are classified, and a conflict is a retry*
below.

**a. Claim + worktree.**

**Re-check blockers at dispatch time.** There is no separate re-check: the
verdict that named this package was computed from a fresh Todo read and fresh
blocker reads immediately before this dispatch, so it already is the re-check.
A blocker this run processed but did not close — it ended in `Question` or
`Doing` — is neither in Todo nor closed, so the script skips its dependents
(`skipped: blocked by #<b> (not closed)`) and never names them in `next:`.
This degrades to the ordinary skip on purpose: a package whose precondition
did not land is exactly as un-runnable as one whose blocker was never in Todo
at all.

A skip is never an abort and never a Question. Record it and continue — the
same rule as every other failure mode in this skill.

**A `lane:prose` package needs the prose lane installed.** The prompt
engineer is an optional plugin, not a dependency. For a package carrying
`lane:prose`, run
`python "${CLAUDE_PLUGIN_ROOT}/scripts/gatekeeper/prose-lane-available.py" "<local_path>"`
before claiming it. `exit 2` (unavailable) → **skip this package** exactly
like a blocked one: leave the card in **Todo**, cut no worktree, start no
session, add it to the skip set with `prose lane not installed`, and run the
verdict again (step 2, *The run's skip set*). A session
started on a skill that does not exist would burn the `failed` retry and end
in Question for something a human fixes with one settings line.

**Gate on the previous packages — verify, do not assume.** "Previous
packages" here are the packages whose 2c reaction this run has finished but
which are **not closed**: those it left in Question, or in Doing, that may
still have an open PR. A package in flight is not one of them — its PR is
expected to be open. Skip this gate while there is none (Step 0's pre-flight
already swept every carried-over `pkg/*` PR), so the run's first start never
runs it.

```
open_prs = list_prs(project_id, status="open", omit_body=True, omit_nulls=True, limit=50)
```

Keep the entries whose head branch starts with `pkg/<id>-` for one of those
packages. For each one kept:

- **none kept** → proceed; each of them either never opened a PR
  (`blocked`/`failed` before Phase 5) or no longer has one open — either way
  this worktree's base is honest.
- **kept**, and that package's latest event is `ci-green` → one more merge
  attempt, the full 2c classification below, before continuing — at most once
  per package across the run; a later gate treats it as the next case. If it
  merges, proceed normally.
- **kept** and it still will not merge, or its latest event is not
  `ci-green` → **continue anyway**, and record
  `sequencing: package <id> left PR #<x> open` in the report, once per
  package across the run. From here the run knowingly cuts this worktree from
  a base that lacks `<id>`; the conflict retry in 2c handles the fallout. Do
  not stop the run and do not skip the remaining packages.

- Branch name: `pkg/<id>-<slug>` (slug = title, lower-case, `[^a-z0-9]+` → `-`,
  trimmed, max 40 chars).
- **Find the branch before claiming the package**, in this order:
  1. A worktree a crashed attempt left for that branch → you will reuse it;
     skip the check below. How to find and identify it: the agent-worktree
     skill, "Identity and re-entry guarantees".
  2. No worktree left → run, and read its one stdout line and its exit code:

     ```
     python "${CLAUDE_PLUGIN_ROOT}/scripts/package-branch.py" "<local_path>" "pkg/<id>-<slug>"
     ```

     - **exit 0** (`branch: existing`) → the branch already exists, locally or
       on `origin`; the script has made it a local branch at its tip. Create
       the worktree **without** `base`.
     - **exit 3** (`branch: new`) → the branch exists nowhere. Create the
       worktree with `base=<default branch>`.
     - **exit 1** (`error: …`) → **skip this package**: leave the card in
       **Todo**, cut no worktree, start no session, add it to the skip set
       with `branch check failed: <error line>`, and run the verdict again
       (step 2, *The run's skip set*). Never read an
       error as `new`: a fresh cut from the default branch would discard any
       commits the branch already carries.
- `update_ticket(project_id, ticket_id, custom_fields={"Status": <native Doing>}, response="light")`. Every `update_ticket` and `merge_pr` in this skill passes `response="light"` — a light echo (`seretos-agents/agent-project-issues#314`) — and reads nothing out of them but `pull_request.merged` and, on a merge, `pull_request.merge_commit_sha`.
- Reuse the left-over worktree, or create it as the check decided:
  - exit 0 → `worktree_create(repo_root=<local_path>, branch="pkg/<id>-<slug>")`,
    no `base` — the branch carries the package's commits from an earlier run
    or another machine, and re-cutting it from the default branch discards
    them.
  - exit 3 → `worktree_create(repo_root=<local_path>, branch="pkg/<id>-<slug>", base=<default branch>)`.
    Keep `base` here: without it a new branch is cut from whatever
    `<local_path>` has checked out.

  Take `path` from the record, and keep both its `id` and its `path` for
  removal: step 2d passes the two together.

**b. Start the package session — yourself, from this turn.** No subagent
wraps the process: a task-notification for a backgrounded Bash command is
delivered to the **main** session, and a subagent that ends its turn to wait
is terminated, not suspended (lower plugin #83/#88). So **you** start the
process, with `Bash(run_in_background: true)`, through the bundled script —
never by typing the `claude` command yourself:

```
bash "${CLAUDE_PLUGIN_ROOT}/scripts/start-package-session.sh" [--lane prose] <project_id> <id> "<worktree_path>" <default branch> <attempt>
```

**The lane picks the entry, and nothing else.** Read the package ticket's
labels (Step 1a's `get_ticket` already returned them). A package carrying
`lane:prose` is started with `--lane prose`, which makes the script start
`/agent-autonomous-prompt-engineer:process-prompt-engineer`; any other
package is started without the flag, exactly as before, and gets
`/agent-autonomous-developer:process-developer`. The gatekeeper derived the
label from the package's paths (`scripts/gatekeeper/classify-lane.py`); you
never judge a lane yourself and never pass a skill name — the script owns the
lane → entry table. Both entries take the same parameters and post the same
`adev:event v1` comments, so everything below — event reading, the pre-retry
CI check, triage, the merge-outcome classification, the rebase retry, Step 0
and the 2a gate — is the same for both lanes. A re-dispatch of a package
(`attempt+1`, for any reason) always uses the same lane as its first start.

The script owns the mechanics (run directory, launch lock around the start,
stream/stderr files, exit marker — see its header) and prints `RUNDIR=…`
first, then `COST_USD=<v>`, `DURATION_MS=<v>` and `TURNS=<v>`, and
`EXIT=<code>` last. Then go on with the next id of the same `next:`; once
the last one is started, **stop and wait for a completion notification**, as
described in the *Waiting rule* below. Do not poll the ticket and do not read
the stream. Start only what a verdict's `next:` named, or what a 2c reaction
itself starts for its own package (a re-dispatch, the split session); while
sessions run, start nothing else. CI rounds and three review rounds all happen inside that
process; hours are normal.

**Keep this session's three values.** From the completion notification's
output, take the values of `COST_USD=`, `DURATION_MS=` and `TURNS=` for this
package and this attempt, and keep them until the comment that reacts to this
session's end is posted — they go on that comment's `ato:event` block (see
`<session>` in 2c). A line printed with nothing after `=` is an empty value;
keep it empty and never guess one. This applies to each package session you
start through this script — the first start, any `attempt+1` re-dispatch and
the rebase retry — and each new start replaces the previous session's values.
The gatekeeper split session of 2c prints the same lines, but it is not a
package session: its values are not kept and go on no block. The script's output
is the only source for them: you never read `stream.jsonl` into your context
(the orchestrator stays free of project content), not even for these numbers.
`EXIT` and `RUNDIR` are informational; `tail -n 3 "<RUNDIR>/stderr.txt"` is
allowed to classify a crash.

**c. Read the ticket, react.** The exit code is informational; the truth is
the ticket. Call

```
list_comments(project_id, ticket_id=<package>, order="desc", limit=3, body_max_chars=600)
```

and take the **first** comment whose body contains `<!-- adev:event`. If none
of the three carries it, repeat the call once with `limit=10` (same
`body_max_chars`); only if that also has none is it "no terminal event". When
the full text of a `blocked`/`failed` event is needed for a Question comment
or for triage, fetch exactly that one comment with
`get_comment(project_id, comment_id=<its id>, ticket_id=<package>)`. Parse
the block as dumb `key: value` lines (`event`, `package`, `attempt`,
`rounds`, `pr`, `ci_run`; empty = unknown; unknown keys ignored).

**Escalations, triage answers and merges also carry an `ato:event v1` block.**
External tooling counts them from that block, never from the human lines
around it. The block comes only from the bundled script, never typed by hand:

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/run/ato-event.py" render --event <event> --package <package id> [--reason <reason>] [--pr <n>] [--merge-sha <sha>] [--cost-usd <v>] [--duration-ms <v>] [--turns <v>]
```

`<package id>` is the package ticket's id — the epic's id when the package is
an epic. Each site below spells out its exact arguments in the short form
`ato-event.py render …`; always run it as the full command above. Pass the
values a site names — the event, the reason and the other arguments come from
the site, never from you (the script owns the vocabulary,
`agent-ticket-orchestrator#63`) — plus `<session>`, which every site ends with.

**`<session>` stands for `--cost-usd <v> --duration-ms <v> --turns <v>`**,
filled from the one package session whose end this comment reacts to — the
values kept in step 2b. Each session's values go on at most one block: once a
comment carrying them is posted, they are spent. Fill `<session>` with empty
values (`--cost-usd "" --duration-ms "" --turns ""`) when no package session of
this run whose values are still unposted precedes the comment — a Step 0
pre-flight reaction to an earlier run's PR, the 2a gate's repeated merge of a
package whose earlier comment already carried its values, or the
`split-failed` escalation after a gatekeeper split session. Never copy another
session's numbers into an empty slot, and never add sessions together. Put
the script's stdout verbatim into the body of the comment that site names,
**after** that comment's existing text; the block replaces no line of it. If
the script exits non-zero, post the comment anyway with its `error: …` line
where the block would go, and carry on with the column move or close exactly
as planned: a statistics block never holds up an escalation or a close.

Then react to the latest event:

| latest event | you do |
|---|---|
| `ci-green` | `merge_pr(project_id, pr_id=<pr>, response="light")`, no `merge_method`. Children of an epic close through `Closes #<n>` in the PR body — you do not close them. **Verify `pull_request.merged == true` in the response** before treating it as merged. Then **record the merge** (below), then **close the package ticket** (below), then remove the worktree (step 2d): `worktree_remove(environment_id=<id>, checkout_path=<path>)`. If the call errors or returns `merged: false`: **classify before reacting** — see *When the merge fails* below. Every other place in this skill that runs "the `ci-green` reaction" — Step 0, the 2a gate, the pre-retry CI check, the rebase retry — runs this whole row, the merge record included. |
| `blocked` | Triage before you retry or escalate — see *Blocked and failed events are triaged before they cost a retry* below. |
| `failed`, or no terminal event (non-zero exit, or the latest event is a non-terminal one like `pr-opened`/`ci-red`/`review-verdict` — the process died mid-pipeline) | **First**, if a PR already exists for this package, run *The pre-retry CI check* below — it can resolve the package (straight to the `ci-green` reaction) without spending anything. Only when that check does not resolve it: run *The failed verdict* below and do exactly what its `verdict:` line says — retry, triage, or Question. |

**Close the package ticket — only after a verified merge.** One call on the
package ticket, the epic when the package is an epic:

```
update_ticket(project_id, ticket_id=<package>, status=<closed>, response="light")
```

`<closed>` is the provider's closed status value; which value that is, per
provider, is in the agent-project-issues skill, "Pull requests: closing the
ticket on merge" — never hardcode one. The call is idempotent: a single
ticket may already be closed by its own `Closes #<n>` line, and closing it
again changes nothing, so make the call anyway. An epic is never closed by
its PR — only its children are — so without this call a finished epic
would stay open forever. You do not close the children. Add the package id
to `done_this_run`. This close is the only place this skill records a
finished package; there is no finished column to move the card to.

**Record the merge — after the verified merge, before the close.** One
`add_comment` on the package ticket (the epic when the package is an epic):
the line `Merged PR #<pr> (<sha>).`, followed by the block of

```
ato-event.py render --event merged --package <package id> --pr <pr> --merge-sha <sha> <session>
```

`<sha>` is `pull_request.merge_commit_sha` from the `merge_pr` response when
it carries one. When it does not, call `get_pr(project_id, pr_id=<pr>)` once
— read-only — and take its `pull_request.merge_commit_sha`; for a PR the
merge-failure table finds already merged, the `get_pr` you just made is that
call. If that is empty too, pass `--merge-sha ""`, write the line as
`Merged PR #<pr>.`, and post the comment anyway: never skip it, or the merge
goes uncounted.

A `pr-opened` or `ci-red` event seen *while the process is still alive* is
not terminal — but you never see that state, because you only act after
the process has ended. CI waiting is the lower plugin's job,
inside its own process. If the latest event after the process ended is
`pr-opened` or `ci-red`, the process died mid-CI-loop: that is the "none"
row above.

**Blocked and failed events are triaged before they cost a retry.** A `blocked` event means the
lower plugin genuinely could not decide something — but "genuinely could not decide" and "a retry
would change nothing" are not the same fact, and the old unconditional path (set aside, one full
retry session at the end of the run, no matter what) spent a whole session on cases that told us
in their own text that a retry was pointless. Incident, `agent-project-issues` package #265
(`agent-ticket-orchestrator#7`): the `blocked` event's own text predicted a Codex re-review would
"very likely just exhaust the cap without new information" — a human who happened to be watching
answered it from the ticket comment alone, no retry session needed. A `failed` event after the
retry can be the same thing: its summary names the finding that kept recurring and the fixes it
could have taken, and the ticket settles which one.

This procedure runs for **a `blocked` event, or a `failed` event whose failed verdict is
`triage`** (see *The failed verdict* below). Below, *the event* is the one it runs for:

1. Dispatch the **triage** subagent (fresh, unnamed, synchronous) with the event's full text
   verbatim — the one comment fetched with `get_comment` as described at the top of 2c — and its
   `event:` value (`blocked` or `failed`) and `attempt:` value, plus `project_id`, `package`,
   `local_path` and `lane=<code|prose>` (`prose` when the package carries `lane:prose`). For a
   `blocked` event that text is the question, options, recommendation and what was already
   checked; for a `failed` event it is the failure summary, which triage reads as the question.
   It reads ticket, comments, siblings and code — the same test the `clarifier` already applies
   to Backlog questions — and ends with one of two status lines: `STATUS: ANSWERED` (a chosen
   option plus reasoning) or `STATUS: ESCALATE` (why it is not answerable from context). An
   `ANSWERED` may carry one block directly above its status line: `<!-- triage:split v1 … -->`
   (item 3) or `<!-- triage:external v1 … -->` (item 5). Look for both before you react; a block
   is never ignored, so an `ANSWERED` with either block never takes item 2's re-dispatch.
2. **`ANSWERED`, and the answer carries neither a `triage:split v1` nor a `triage:external v1`
   block** →
   `add_comment(project_id, ticket_id=<package>, body=…)` with heading
   `## Blocked triage (run)` (the same heading for a `failed` event — it is the triage-once
   record for both), the question, the chosen option, and the reasoning, followed by
   the block of
   `ato-event.py render --event triage-answered --package <package id> <session>`
   — then immediately re-dispatch (step 2b, same script, `attempt+1`, same worktree). The lower plugin's
   `context-extractor` re-reads the ticket transcript on the next attempt and picks the answer up;
   no change to its contract. Do **not** wait for every other Todo package to have its turn first —
   the whole point is that nothing about this answer changes by waiting.
3. **`ANSWERED`, and the answer carries a `<!-- triage:split v1 … -->` block** → the prose lane
   found requirements it may not build, and the answer is to split them into a code ticket. Only
   a `blocked` event reaches this item; triage writes the block for no `failed` event. A
   re-dispatch would hit the same wall, so the split replaces it:
   1. `add_comment(project_id, ticket_id=<package>, body=…)` with heading
      `## Blocked triage (run)`, the question, the chosen option, the reasoning, and the
      `triage:split v1` block copied verbatim from triage's answer, followed by the block of
      `ato-event.py render --event triage-answered --package <package id> <session>`.
      The `triage:split v1` block is what the gatekeeper reads; it ignores the `ato:event`
      block, which carries a different marker.
   2. Remove the worktree (step 2d): `worktree_remove(environment_id=<id>, checkout_path=<path>)`. Do not move the card — it stays in **Doing** — and
      do not re-dispatch the package.
   3. Start exactly one gatekeeper split session, yourself, with `Bash(run_in_background: true)`:

      ```
      bash "${CLAUDE_PLUGIN_ROOT}/scripts/start-package-session.sh" --gatekeeper-split <project_id> <package> "<local_path>"
      ```

      It runs the gatekeeper on this one ticket, from the main checkout, with the two arguments
      that let it file the code half and move both tickets to Todo. The package stays in the
      in-flight set; go on with the loop (step 2, *The loop*, item 6), and continue with item 4
      below when this session's completion notification arrives. While it runs, the gatekeeper
      is the ticket's one writer: you do not comment on it or move it.
   4. Scan the headings with
      `list_comments(project_id, ticket_id=<package>, order="desc", limit=20, body_max_chars=200)`.
      For a `## Lane split (gatekeeper)` comment **newer than your `## Blocked triage (run)`
      comment**, fetch that one comment in full with
      `get_comment(project_id, comment_id=<its id>, ticket_id=<package>)`. When its
      `gatekeeper:lane` block carries `code_ticket: #<n>`, the split landed: record the note
      `split: code half #<n>` for the original. The split session has already put both
      tickets where they belong (Todo, or Question when the gatekeeper had to ask); you move
      neither. The original leaves the in-flight set; return to the top of the loop (step 2,
      *The loop*): the next verdict decides what runs. The original carries `blocked_by` its code half, so the verdict names the
      code half first and the original only once the code half is closed.
   5. No such comment, or its block carries no `code_ticket:` → `add_comment` with one line — *"Escalated: the gatekeeper split session
      ended without a lane split — see the `triage:split` block above."* — followed by the block of
      `ato-event.py render --event escalated --package <package id> --reason split-failed <session>`,
      → **Question**, note `split-failed`. The `triage:split v1` block stays on the ticket, so the next gatekeeper pass a human starts
      finds the card and applies the split into Planned.
4. **`ESCALATE`** →
   - on a `blocked` event: `add_comment` with the original question plus one line —
     *"Escalated: not answerable from ticket, comments or code — see the blocked event above."* —
     followed by the block of
     `ato-event.py render --event escalated --package <package id> --reason blocked <session>`,
     → **Question**, remove the worktree (step 2d, `worktree_remove`).
   - on a `failed` event: the `escalate` reaction of *The failed verdict* below — its comment,
     its `--reason failed` block, **Question**, worktree removal — with triage's reason as one
     more line of that comment.
5. **`ANSWERED`, and the answer carries a `<!-- triage:external v1 … -->` block** (a `blocked`
   or a `failed` event alike) → the change the acceptance criterion needs lies in another
   project, so another session here could only build around it, and might go green and close the
   ticket with the symptom still there. No re-dispatch:
   1. `add_comment(project_id, ticket_id=<package>, body=…)` with heading
      `## Blocked triage (run)` — the triage-once record, as in item 2 — carrying the question,
      the chosen option, the reasoning, the `triage:external v1` block copied verbatim from
      triage's answer (its `project:` and `change:` lines are what let a human act without this
      run's transcript), the line *"Escalated: the change this package needs lies in another
      project."*, followed by the block of
      `ato-event.py render --event escalated --package <package id> --reason external-dependency <session>`
      — that block only, no `triage-answered` block on this comment.
   2. → **Question**; remove the worktree (step 2d, `worktree_remove`). Note
      `external-dependency` in the report.

   Start no session, spend no retry, create no ticket, and make no call against any project but
   this run's `project_id`: the other project is named in the comment, never written to.

   Do not spend a retry session on a question triage already told you a retry cannot resolve.
6. **Triage once per package per run.** Before dispatching triage for a `blocked` event, check
   whether this package's ticket already carries a `## Blocked triage (run)` comment from earlier
   in this run
   (`list_comments(project_id, ticket_id=<package>, order="desc", limit=20, body_max_chars=200)`,
   search for the heading). If it does, a second `blocked` event goes straight to
   the `ESCALATE` reaction above, with its block rendered by
   `ato-event.py render --event escalated --package <package id> --reason triage-reblocked <session>`
   in place of the `--reason blocked` one — a triage-answered redispatch that blocks again means the answer
   did not hold or a materially different question surfaced, and either way a second guess is not
   this system's to make alone. For a `failed` event the same scan has already been made: it is
   the failed verdict's `triage_spent` field, and the script answers `escalate` when that field is
   `true`, so a `failed` event never reaches triage twice. The bound is shared — a triage spent on
   either event kind spends it for both. The split session of item 3 inherits this bound: it takes the
   place of the triage-driven re-dispatch, so a package gets at most one of the two per run.

This replaces the old two-stage design entirely: there is no more "second pass at the end of the
run" for `blocked` packages, and `blocked_list` does not exist. A `blocked` event is triaged the
moment it is read, exactly like every other reaction in this step.

**When the merge fails — classify before reacting.**

A merge failure is not one thing. Call `get_pr(project_id, pr_id=<pr>)`
**once** and read `pull_request` — its `mergeable_state` and the merge error
text. The *what you see* entries below are the cause categories of the
agent-project-issues skill, "Pull requests: why a merge is blocked", which
maps each provider's values onto them. If the state is *not computed yet*,
`Bash("sleep 20")` once and fetch a **second and
last** time — never a third; where that skill says the value never fills, do
not fetch a second time, classify from the error text. Then, in this order:

| what you see | what it is | you do |
|---|---|---|
| already merged | already merged — a race, or a human merged it by hand | treat as a successful merge: record the merge (the `get_pr` above supplies `merge_commit_sha`), close the package ticket, remove the worktree (step 2d, `worktree_remove`). Note `merged externally` in the report. |
| conflict, or the merge error text names a conflict | **conflict** — the base moved | **the rebase retry** below. Not a Question. |
| behind | base moved, no textual conflict, but the branch is not up to date | **the rebase retry** below — the session finds a clean rebase and goes straight to push + CI. |
| gate open: CI, review or draft | branch protection, a required review, a required check | `add_comment` with the exact error and the `mergeable_state`, followed by the block of `ato-event.py render --event escalated --package <package id> --reason merge-failed <session>`, move the card to **Question**, remove the worktree (step 2d, `worktree_remove`), record `merge-failed` in the report. A human decides. |
| a permission error (`pulls.merge`, 403, "not permitted") | permission | `add_comment` with the exact error, followed by the block of `ato-event.py render --event escalated --package <package id> --reason merge-failed <session>`, move the card to **Question**, remove the worktree (step 2d, `worktree_remove`), record `merge-failed` (reachable only if the permission was revoked mid-run; Precondition 3 refuses the project otherwise). |
| not computed yet, still after the second fetch, and the error text names nothing | unknown | `add_comment` carrying the block of `ato-event.py render --event escalated --package <package id> --reason merge-failed <session>`, **Question**, remove the worktree (step 2d, `worktree_remove`), `merge-failed (state unknown)`. Never guess a conflict from silence — a wrong guess costs a whole session. |

A **conflict is mechanical** and belongs to this system. Everything else on
this table is a decision or a configuration, and belongs to a human. See
*Why "retry" is never a valid Question*.

**The pre-retry CI check — waiting is not failing.** A process can end on `failed` or a
non-terminal event for a reason that has nothing to do with the package: it can die while a gating
CI run has not finished yet, or even after that run has already finished green, simply because
the session ended before it read the result. Two independent incidents escalated to Question on
exactly this (`agent-ticket-orchestrator#8`): `agent-worktree` package #165 (one CI run green,
the other still executing when the session exited) and `agent-project-issues` package #268 (**both**
gating runs had already completed successfully before the session exited — there was nothing left
to wait for, let alone decide). Before running *The failed verdict* below:

1. If the latest event carries a `pr:` value, or `list_prs(project_id, head="pkg/<id>-<slug>",
   status="open", limit=5)` finds one, call `get_pr(project_id, pr_id=<pr>)` once and
   `list_pipeline_runs(project_id, commit_sha=<pr.head.sha>, limit=20)`. Read the runs per the
   agent-project-issues skill, "Reading a run's `status` and `conclusion`".
2. **The head commit is CI-green**, and `mergeable_state` does not read as a conflict per
   the table above → the package is finished in every way that matters even though the process
   never said so. Go straight to the `ci-green` reaction (merge, verify `merged: true`, record the merge, close the package ticket)
   **without spending the retry**.
3. **At least one run has not finished** → the package is only waiting.
   `Bash("sleep 60")` once and re-check — the same one-more-look pattern the merge classification
   above already uses, never a third check here either. Still not finished → *now* the failed
   verdict decides; this is one extra look, not an unbounded wait, and it does
   not conflict with *Waiting rule* below (that rule is about never polling CI in place of the
   lower plugin's own Phase 6 loop — this is a single, bounded recheck of a process that has
   already ended, not a wait *inside* a running process).
4. **A run failed** → this is a genuine `failed`; the failed verdict decides.
5. **No PR exists yet for this package** → nothing to check; the failed verdict decides.

**The failed verdict — a script decides retry, triage or Question.** Whether a `failed`/no-terminal
ending gets its one retry, goes to triage, or goes to Question is decided by a script, never by
you. Build its input from the ticket and from what you know of this run, one field each:

- `failures` — how many of this package's sessions in this run ended `failed` or with no terminal
  event, this one included (an integer ≥ 1).
- `terminal` — `"failed"` when the latest `adev:event` is `failed`, otherwise `"none"`.
- `rounds` — the latest `adev:event`'s `rounds:` value, verbatim, as a string; `""` when it has
  none.
- `triage_spent` — `true` when the heading scan
  `list_comments(project_id, ticket_id=<package>, order="desc", limit=20, body_max_chars=200)`
  finds a `## Blocked triage (run)` comment posted in this run, otherwise `false`.
- `sessions` — how many package sessions this package has had in this run, this one included
  (the rebase retry and every `attempt+1` count; the gatekeeper split session does not).
- `parallel` — this run's n.
- `rebase_sessions` — how many of those `sessions` were rebase-retry sessions (`0` or `1`).

Pipe the one JSON object to the script:

```
{"failures": <n>, "terminal": "failed|none", "rounds": "<rounds verbatim>", "triage_spent": <true|false>, "sessions": <n>, "parallel": <n>, "rebase_sessions": <k>}
```

The session ceiling is the script's: it applies the one that fits `parallel` and
`rebase_sessions`, and you never compare `sessions` against a number yourself.

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/run/failed-verdict.py"
```

It prints `verdict:` and `reason:` lines. Act on `verdict:` alone; the order in which the script
weighs its inputs is the script's, not yours to re-derive:

- **`verdict: retry`** → **one** fresh start (step b, same script) with `attempt+1`, same
  worktree. When it ends, react to its latest event from the top of 2c.
- **`verdict: triage`** → run *Blocked and failed events are triaged before they cost a retry*
  (above) with this `failed` event as the event. Its `ANSWERED` re-dispatches `attempt+1`; an
  `ANSWERED` carrying a `triage:external v1` block takes that procedure's item 5 reaction
  instead (`--reason external-dependency`, no re-dispatch); its `ESCALATE` is the `escalate`
  reaction just below.
- **`verdict: escalate`** → `add_comment` summarising this run's attempts of the package (event,
  `rounds` with the findings-vs-infra split, `pr`, every `RUNDIR`) and the script's `reason:`
  line, followed by the block of
  `ato-event.py render --event escalated --package <package id> --reason failed <session>`,
  → **Question**, remove the worktree (step 2d, `worktree_remove`).
- **Exit 1** (an `error: …` line, no `verdict:` line) → there is no verdict. Take the `escalate`
  reaction, with the `error:` line in the comment in place of the `reason:` line. Never work out
  a verdict yourself instead.

**The rebase retry.** One attempt, once per package per run, at every n — a
package that a second sibling merge leaves `dirty`/`behind` after its rebase
session goes to Question as `merge-conflict` (item 3, below). It is a budget
independent of the `failed`-retry budget above and the triage-driven
re-dispatch a `blocked` event, or a `failed` event the failed verdict sends to
triage, can trigger (see *Merge outcomes are classified,
and a conflict is a retry* below for why they do not share a counter).

1. **Reuse the worktree.** You have not removed it yet at this point in 2c,
   and it is on `pkg/<id>-<slug>` with the package's commits. Do **not**
   remove and re-create it. If it is genuinely gone (this `run` resumed after
   a crash), reuse the worktree left for that branch; only if there is none,
   `worktree_create(repo_root=<local_path>, branch="pkg/<id>-<slug>")` —
   **omit `base`**, the branch already exists remotely. Finding it, its id
   and its path: the agent-worktree skill, "Identity and re-entry
   guarantees". Whichever worktree you end up with, its `id` and `path` are
   now the ones step 2d removes. Never
   re-cut the branch from the default branch: that discards the package's
   commits.
2. **Dispatch, exactly as in step 2b**, same script, `attempt+1`. No extra
   argument to the script or the lower plugin: the lower plugin orients
   itself on the branch (an open PR plus green CI on this exact HEAD plus a
   base that moved means "repair only" to it — see the lower plugin's
   `AGENTS.md`, "Phase 0 orients on the branch instead of taking a
   parameter"). The package stays in flight; its completion notification
   brings you back to item 3 (step 2, *The loop*, item 5). A repair session is short but goes through the CI gate as well — budget
   the same 45-minute rounds.
3. **React to the new latest event.**
   - `ci-green` → back to the top of the `ci-green` row: `merge_pr(…, response="light")`, verify
     `merged: true`, record the merge, close the package ticket, remove the worktree (step 2d,
     `worktree_remove`). Note `merged after
     rebase` in the report.
   - `ci-green` and the merge fails **again** → stop. `add_comment` naming
     both merge attempts, both `mergeable_state` values and both `RUNDIR`s,
     followed by the block of
     `ato-event.py render --event escalated --package <package id> --reason merge-conflict <session>`
     → **Question**, remove the worktree (step 2d, `worktree_remove`), note `merge-conflict` in
     the report.
   - `blocked` → the resolution needs a product decision (two packages
     implemented incompatible behaviour) — the rebase retry's own single
     attempt is already spent, so this does not also draw on the triage
     mechanism below (that budget is for the *primary* `blocked` reaction,
     not a second one inside an already-spent repair attempt). `add_comment`
     with one line — *"Escalated after a rebase attempt: the conflict
     resolution is a decision — see the blocked event above."* — followed by
     the block of
     `ato-event.py render --event escalated --package <package id> --reason rebase-decision <session>`
     → **Question**, remove the worktree (step 2d, `worktree_remove`).
   - `failed`, or no terminal event → `add_comment` with the failure summary
     and both `RUNDIR`s, followed by the block of
     `ato-event.py render --event escalated --package <package id> --reason failed <session>`
     → **Question**, remove the worktree (step 2d, `worktree_remove`). **Do not** spend
     the `failed`-retry budget on a repair session, and do not run the failed
     verdict for it — it already had its own budget, in step 2.

**`ci-green` outranks everything.** Before moving any card to **Question**
for any reason, re-read its latest `adev:event`. If it is `ci-green`, the
package's *work* is finished and only the merge is left — the only reactions
available to you are exactly this classification table and nothing else.
Never write Question for a reason unrelated to the merge, never leave a
`ci-green` package in **Doing**, and never carry a stale escalation from an
earlier attempt forward past a later `ci-green`. Only the **latest** event
counts — that is why you always read `list_comments(order="desc", limit=3, body_max_chars=600)` and take
the *first* `adev:event`, before every decision, including a triage-driven
re-dispatch and every escalation.

**d. Worktree removal.** Every place in this skill that removes a package's
worktree makes this one call:

```
worktree_remove(environment_id=<id>, checkout_path=<path>)
```

Both values come from the **same** worktree record of this package — the
tool rejects an id and a path that do not name the same worktree. That
record is the one step 2a created or reused, or the one the rebase retry
re-created. When this run created none — a Step 0 carried-over PR, or a
package this run re-entered after a crash — it is the worktree entry for
`pkg/<id>-<slug>`, found as in step 2a (the agent-worktree skill, "Identity
and re-entry guarantees"); no entry means there is nothing to remove. Never
call `worktree_remove` with only one of the two: a call without
`checkout_path` is refused.

Then read the result:

- **Removed** → continue.
- **A Windows directory lock** → follow the agent-worktree skill's recipe for
  it; its retry passes both arguments too. If it still fails, record
  `manual cleanup: <path>` and continue.
- **Refused with a message that starts `worktree-remove-guard: denied`** →
  the guard could not confirm that the checkout is clean and fully pushed —
  typically it holds uncommitted changes or commits not on
  `origin/<branch>`. This is not a lock, and the refusal is doing its job: it
  keeps a crashed session's unpushed work from being deleted. Do **not**
  retry it with `force`, without `checkout_path`, or with
  `kill_blocking_processes` — even though the agent-worktree skill calls
  `force=True` routine teardown, that does not apply to `run`. Record
  `manual cleanup: <path>` and continue.

A worktree that could not be removed never blocks the next package.

### 3. Final report

One table: `package · result (Done / Question / Skipped) · note · PR
· rounds (from the last event's `rounds`) · attempts`. `Done` in the result
column means the PR merged and the package ticket is closed — a result, not a
column. A package the gatekeeper split session split (2c, *Blocked and failed
events are triaged*) carries the note `split: code half #<n>`, and its result is the one
its later dispatch in this run reached (Done or Question); it is `Skipped`
only when no later verdict of this run named it again. The code half gets a
row of its own like any other package. `note` is empty for a
clean Done, and otherwise one of: `merged after rebase`, `merged externally`,
`merge-conflict`, `merge-failed`, `blocked-escalated`, `external-dependency`,
`manual cleanup: <path>`, `split: code half #<n>`, `split-failed`, or a
`skipped: <reason>` line copied verbatim from the ticket's last `ticket:` line
in a verdict — `skipped: blocked by #<b> (not closed)`,
`skipped: blocker #<b> skipped`, or a skip-set reason
(`skipped: prose lane not installed`,
`skipped: branch check failed: <error line>`,
`skipped: session ceiling reached`).
Above the table, first the line `parallel: <n>` with this run's n, then one
line per carried-over PR found by the Step 0 pre-flight, one line per
`sequencing:` record of the 2a gate, each distinct
`cycle: #a -> #b -> #a, processed in board order` line a verdict printed, each
distinct `held: #<id> overlaps #<other>` line a verdict printed, and the
`todo-verdict error: <line>` line when a verdict failed and ended the loop
early — all named above.

The run is **SUCCESS only if every package reached Done**. Anything else is
**PARTIAL** with the list of what is not Done and which column it sits in. A skipped
package — a split one included — makes the run PARTIAL, correctly — it is not
Done. But it is a **benign** partial that names its own blocker (or its new
code half) and its own next step, unlike a failure; do not blur the two in the
report. Never silently drop a package,
and never write a "not included" list into any PR — the PR belongs to the
lower plugin and describes one package only.

## Waiting rule

This skill never waits on a human and never polls CI. The only thing it ever
waits on is the completion notification of a `claude -p` process it
started itself: a package session (step 2b), or the one gatekeeper split
session of step 2c. Everything slower than that (CI rounds of up to 45
minutes, three review rounds) happens *inside* that process. So a single
package can occupy you for hours; that is fine. While sessions run, wait on
the completion notification of each one in flight, and start only what a
verdict names (step 2, *The loop*) — never an extra package to "use the
time".

The completion notification is the wake. If a fallback wake-up is scheduled at all while a package session
runs, it is 3600 s, never shorter, and it is not a poll: it reads nothing.

## Why there is no dollar budget

`--max-budget-usd` used to cap each package session at $15. It is gone, and it
should not come back in that shape. Four reasons, all measured on the
2026-08-23/24 runs (32 sessions, 14 packages, five projects):

1. **It regulated the wrong quantity.** The figure Claude Code reports is API
   *list price*, which is not what a subscription is billed. Those 32 sessions
   came to $251 list and consumed roughly 23 percentage points of a weekly
   subscription limit — so the $15 cap was about 1.4% of that week's budget,
   not the third it reads like. A ceiling denominated in a currency nobody in
   the loop is actually spending cannot be set correctly by anyone.
2. **It did not hold.** The check only lands between turns: one package
   finished at **$18.40 against a $15 cap** (+23%), while exactly one of the
   32 sessions ever tripped the abort. A ceiling that is 23% porous in one
   direction and near-inert in the other buys no safety.
3. **It aborted at the most expensive possible moment.** The spend is front-
   loaded — context, planning, two critic gates, test-first implementation —
   so an abort after the implementation and before the PR discards everything
   already paid for, and the retry pays for orientation again. Of the $251,
   **$152 (61%) went on attempts that never reached `ci-green`**; the cheapest
   successful attempts were the ones that inherited a worktree with committed
   work in it. Forcing an abort there is the most costly behaviour available.
4. **It manufactured Questions the section below forbids.** A card whose
   comment says "budget was too small" leaves a human exactly one sensible
   move — raise it and put the card back in Todo. That is a retry wearing a
   decision's clothes.

The platform's own session limits already stop a runaway, at a boundary the
platform owns and enforces consistently. Cost control belongs in the pipeline's
shape — fewer dead attempts, work committed so a retry resumes instead of
restarting, the session's own turn on a model that fits what it does — not in a
second ceiling that fires mid-flight. If a package genuinely never terminates,
that is a bug in the lower plugin's round caps, and it is fixed there.

## Why "retry" is never a valid Question

The escalation rule of the ecosystem says a human is asked only for a
**decision**, never for a **retry**. Every level below you — the lower plugin's
plan-critic, test-critic, review and CI gates with their three-round caps, and
this skill's own second attempt — already does the retrying. By the time a
card reaches `Question`, the ticket comment must state a real fork: a
trade-off the ticket and the code do not settle, or an error with two attempts'
worth of evidence that it is not transient. If a human opens a Question card
and the only sensible reaction is "move it back to Todo and kick it again",
then one of the levels skipped its own attempt — that is a **bug in this
system**, to be fixed in the level that forwarded instead of trying, not a
workflow for the human.

A merge conflict is the canonical case this section was written for. The base
moved because another package merged first — nobody made a choice, nothing
about the ticket is in question, and the fix (rebase, resolve, re-verify,
re-push, re-merge) is exactly as mechanical as a red CI run. Treating it as a
Question, as this skill used to, put "move it back to Todo and kick it again"
in a human's hands for a problem this system was always capable of absorbing
itself. See *Merge outcomes are classified, and a conflict is a retry* below.

## Merge outcomes are classified, and a conflict is a retry

**Incident, 2026-08-24, `agent-web-tester`.** Package #4 reached `ci-green`
(PR #14) but sat behind a stale `Question` escalation left over from before
`--max-budget-usd` was removed, so it never merged. Because #4 never merged,
package #5's worktree was cut from the **old** default branch and ran its
full cycle in parallel with #4's still-open PR — the one-at-a-time run's
"never two open PRs" guarantee (see *Why merges stay serial* in § 2) silently
did not hold, because nothing checked it. A human merged #14 by hand; #5 then also reached `ci-green` (PR #16), but
by then the base had moved and PR #16 came back `mergeable_state: dirty`. The
only reaction available under the old contract was to park #16 and
report `merge-failed` — a dead end that needed a human to rebase it by hand,
for a conflict that carried no decision at all.

Three changes close that hole, all documented at their point of use above:

- **Step 0's pre-flight** finishes any `ci-green` package an earlier run left
  unmerged, *before* enumerating Todo — the exact situation package #4 was
  stuck in.
- **Step 2a's gate** verifies, before cutting the next worktree, that the
  packages this run handled but did not close left no open PR behind,
  instead of assuming they did not.
- **Step 2c's merge-outcome classification** tells a conflict (mechanical,
  this system's job) apart from branch protection, a missing permission, or
  an unresolved state (all still a human's job), and gives the conflict case
  exactly one rebase retry before it, too, becomes a Question.

**Independent retry budgets, not a shared counter:** one `failed`/
no-terminal-event retry (2c, now preceded by the pre-retry CI check, which
does not itself spend the budget), one rebase retry (the conflict path), and
one triage-driven re-dispatch when a `blocked` event, or a findings `failed`
after the retry, turns out to be `ANSWERED` — or, when that answer carries a
`triage:split v1` block, one gatekeeper split session in its place (also 2c —
see *Blocked and failed events are triaged before they cost a retry*, above;
`failed-verdict.py` applies the ceiling and triage-once to a `failed` ending). An `ANSWERED`
carrying a `triage:external v1` block spends that slot and starts nothing. A package can legitimately reach `attempt=3` — failed once,
`ci-green` on the second try, conflicted and rebased on the third — and
`attempt` stays a monotonically increasing session counter across all of it,
exactly as it already was. **Hard ceiling: at most three package sessions per
package per run, at most one of which is a rebase session, at most one of
which is a triage-driven re-dispatch.** The split session is not a package
session and does not raise `attempt`; it uses up the triage-driven
re-dispatch's slot. The split reaction itself dispatches nothing: the original
runs again only when a later verdict in the loop names it — after its code
half is closed — as `attempt+1`, inside the same three-session ceiling, and
with triage-once still in force, so a second `blocked` event on it escalates
without triage. A package the verdict names after its third session in this
run joins the skip set instead (step 2, *The run's skip set*). A shared counter would reproduce the exact dead
end this incident describes: a package that spent its one retry on an earlier
crash, then reached `ci-green`, then had nothing left for a purely mechanical
conflict.

The lower plugin (`agent-autonomous-developer`) makes the rebase retry
possible: its `process-developer` skill orients on the branch itself (an open
PR, green CI on the exact current HEAD, and a base that moved means "repair
only" to it) rather than taking a parameter from this skill — see its
`AGENTS.md`, "Phase 0 orients on the branch instead of taking a parameter".
That is why step 2c's rebase retry dispatches with the **same script call**
as an ordinary retry, just `attempt+1`.

## Hard rules

- **No `AskUserQuestion`.** The tool is not granted to this skill and there is
  nobody to answer. A question becomes a ticket comment plus a `Question`
  card.
- **Unnamed dispatches only.** Every `Agent` call is synchronous and without
  `name`; never `SendMessage`, never resume. Retry = fresh dispatch with
  `attempt+1`.
- **One writer per ticket during a session.** While a package session or a
  gatekeeper split session is running, you do not comment on or move that
  ticket. The session writes; you react afterwards.
- **The gatekeeper is started only as the split session.** Only for a triage
  `ANSWERED` that carries a `triage:split v1` block, only through
  `start-package-session.sh --gatekeeper-split`, and at most once per package
  per run (2c). Every other gatekeeper pass is a human's to start.
- **Never edit code**, never run tests, never open or push branches yourself.
  `Edit`/`Write` are not part of this skill's job even if available.
- **Never touch Backlog or Planned.** Never move anything *out of* Question —
  that direction is human-only (→ Todo or → Backlog).
- **Column writes plus the one close are the status channel; comments only where this skill says**
  (failure summary before → Question, the one-line escalation, the
  `## Blocked triage (run)` comment — the external-block one included, which names the other
  project — the one-line `split-failed` escalation, the
  merge-failed notes, the merge-outcome
  classification's own comments: both merge attempts on a persisted conflict,
  the one-line escalation after a `blocked` rebase — and the `Merged PR #<pr>`
  record after every successful merge). The `ato:event v1` block is part of
  these comments, never a comment of its own.
- **Project id comes from the repo's `origin`** (or an explicit argument) and is
  threaded into every call; it is never guessed from a name. Every write goes to that one
  project: a project a triage answer names is reported in a comment, never written to.
- **Starts and merges are serial.** Up to n package sessions in flight
  (`parallel=<n>`, default 1), but never two starts or two merges at once,
  and never two packages with overlapping footprints at once — the verdict
  decides which run together, never you.
- **The lane is a label, and it only picks the entry.** `lane:prose` →
  `--lane prose`; no label → no flag. Never decide a lane yourself, never
  pass a skill name to the script, and never branch on the lane anywhere else.
- **`ci-green` outranks everything.** A package whose latest event is
  `ci-green` may only be reacted to via the 2c merge-outcome classification —
  never moved to Question for an unrelated reason, never left in Doing, never
  judged by a stale earlier event. See *Merge outcomes are classified, and a
  conflict is a retry*.
- **A merge conflict is a retry, not a Question.** One rebase attempt, same
  script, `attempt+1`, before it escalates. Branch protection, a missing
  permission, and an unresolved mergeability state remain human-only.
- **A blocked package is skipped, never reordered past its blocker and never
  escalated.** It stays in Todo and is picked up by the first verdict that
  reports it runnable — later in this run when this run closes its blocker,
  otherwise in a later run. See *1a. Order Todo by dependency*.
- **The loop runs on `todo-verdict.py`'s exit code.** Exit 0 starts every
  id in `next:`, exit 3 waits for a completion notification, exit 2 or exit 1
  ends it. Never continue or stop on a judgement
  from ticket or comment history, and never walk a stored `order:` line.
- **A dependency cycle never stops the night.** Report it, process the
  cycle's members in board order after everything else, continue.
