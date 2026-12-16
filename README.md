# swarm-agents

Single-user Linux worker for supervised edits to trusted Git repositories. One Pi request at a time, a local SQLite queue and a separate Git worktree for each implementation. No inference server or credentials included.

## Install or migrate from v3

Requires Bash, flock, Git, /usr/bin/python3 (3.9+ with SQLite) and Pi. Configure a direct provider in ~/.pi/agent/models.json with the same alias as its host, port 8081, path /v1 and a public GET /v1/models advertising qwen4. The worker checks the host or its Tailscale addresses. Use a trusted network. Pi extensions are disabled.

```bash
./install.sh --dry-run
SWARM_PROVIDER=gpu-host ./install.sh --install
export PATH="$HOME/.local/share/lamai-swarm:$PATH"
swarm probe
```

Replace gpu-host with your alias on the first install or migration. Later run `git pull --ff-only && ./install.sh --upgrade`. The worker backs up changed executables and retains the queue, symlinks and worktrees. It stores the alias in ~/.local/share/lamai-swarm/provider. Pause any active timer before upgrading. No edits to interactive Pi settings.

## Workflow

```bash
swarm add /path/to/repository "Clarify the introduction" README.md
swarm run
swarm list
swarm show 1
# After reading and accepting the plan
swarm approve 1
swarm run
swarm show 1
```

Use the actual ID. Each run processes the oldest eligible job. Replan with `swarm replan ID`, resume a paused step with `swarm retry ID`, or cancel with `swarm cancel ID`. Review and test in the printed worktree. Only after committing there, `swarm draft ID main --push` explicitly pushes and opens a draft via gh. Fetch origin first. The remote tracking base must match the job.

Only select nonsecret committed text files. Prompts must fit under 48 KB. The queue retains full snapshots locally. Credential filtering is heuristic. Git hooks and filters can run as your user. No sandbox for repository code. The optional `./install.sh --enable-timer` polls every two minutes after a successful probe. `./install.sh --rollback` removes managed units and archives state, leaving worktrees intact.

Run `bash tests/smoke.sh` without network, GPUs or real credentials.

## Supervised review (v4)

* Use `swarm feedback 2 "Keep numeric protocols compatible"` on a pending plan. Run the queue again. This retains the original commit, appends the feedback and requires fresh approval.
* `swarm show 3` displays the plan once. `swarm diff 3` shows tracked changes from the pinned base, including local commits.
* `swarm review 3` requests an advisory review in a fresh Pi session using the same model. It receives the task, feedback and before/after contents of selected files, without the planner's rationale. Check the current files for secrets first. The combined prompt must fit under 48 KB.
* For a trusted, standard-library Python job such as the calculator, pull the runtime once with `docker pull python:3.13-slim`, then use `swarm qa 3`. Requires Docker access. Only selected top-level Python files are copied via stdin. The disposable container has no host mounts or network. Test output is untrusted. No tests discovered or a failing suite returns an error. Repositories requiring fixtures, packages or builds need their own checks.

These checks are explicit and advisory. Neither changes job state, repairs files nor authorizes publishing. Rerun after edits. The timer never starts containers.

### Review policy

The worker computes the verdict from the highest validated severity. Critical findings require human review. Major findings request revision. Minor and informational findings are advisory. Empty findings mean acceptance. No verdict grants permission to publish.

## Role routing

Without a routes file the original local provider remains the sole route. To enable fallback, create a private ~/.local/share/lamai-swarm/routes.json. Replace sample hosts, ports and model IDs with your own. Each route is tried once per request in order. Connection failures, unavailable local models, deadlines and failed or empty Pi responses advance to the next route. When all routes fail, queued steps use the bounded outage schedule below. Malformed application JSON follows the existing validation policy.

```json
{
  "default": ["primary", "secondary", "proxy"],
  "roles": {"reviewer": ["secondary", "primary", "proxy"]},
  "backends": {
    "primary": {"provider":"gpu-host","host":"gpu-host","port":8081,"model":"qwen4"},
    "secondary": {"provider":"other","host":"other","port":8080,"url":"http://other:8080/v1","model":"local-model","timeout":120},
    "proxy": {"provider":"gateway","host":"example.org","port":443,"url":"https://example.org/v1","model":"remote-model","cloud":true,"key_env":"GATEWAY_KEY"}
  }
}
```

Local URLs must expose an unauthenticated models list. Omit url to reuse a named Pi provider. Only add trusted endpoints. Remove proxy from both lists if you want local-only operation. Cloud routes send selected snapshots and prompts and may incur costs on retries. Use HTTPS and a key variable available to the invoking process, including systemd for unattended use. Set provider-side spending limits. Never store keys in routes.json. Default Pi deadline is 180 seconds per attempt. Roles include planner, developer, reviewer and probe. Run `swarm workers reviewer` for availability without inference and `swarm probe` to exercise routing. Run `python3 tests/routes.py` from the checkout for loopback tests.

## Observability

`swarm history ID` lists UTC state changes, review verdicts, inference attempts and QA timings from this upgrade onward. `swarm metrics` aggregates timed attempts by role, backend and outcome, including retries. A response means transport success only. Elapsed time includes endpoint checks and Pi startup. Events contain no prompts or model replies. The jobs table still holds snapshots. Text mode does not provide authoritative billing or token counts.

## Bounded verification

Run `swarm verify 3` for Docker QA followed by a fresh review. A failed test or blocking verdict exits nonzero. Use `swarm verify 3 --repairs 2` to allow at most two speculative attempts per invocation. Repairs may send the last 2,000 characters of failing unittest output to the repair route. Use only nonsecret fixtures. Critical findings, invalid responses and infrastructure errors stop the loop. Candidates cannot edit test modules and must pass both stages. A successful candidate is saved as a private patch after checking it against the current worktree. Inspect the printed file and use `git apply /absolute/path.patch` from that worktree if satisfied. Rerun verification after applying. No automatic changes to the worktree, commits or publishing.

## Project instructions and curated memory

From a repository root, register reviewed text with `swarm profile "$PWD" "$PWD/AGENTS.md" "$HOME/.agents/skills/tdd/SKILL.md"`. This copies up to five files (8 KB each) as guidance. No scripts or plugin tools are loaded. Register again to refresh or use `swarm profile "$PWD" --clear`.

Use `swarm remember "$PWD" "Preserve existing CSV headings"`, `swarm memory "$PWD"` and `swarm forget "$PWD" 1`. Only the latest ten decisions and registered instructions are captured in **new** jobs and sent to configured models. Deleting a note does not erase older job snapshots. Use nonsecret guidance. Paths to the repo and instruction files must be absolute. Worktrees have separate profiles.

## Read-only exploration

`swarm explore "$PWD" "Which assumptions deserve a regression test?" README.md` creates a research job on the explorer route. Use `swarm run` or the timer and read the report via `swarm show ID`. Verified excerpts establish where a quote came from. Interpretations still need review. The report cannot enter the implementation queue. Create a separate development task if desired. Exploration has no internet or live tools.

## Monitoring over SSH or in Herdr

In a dedicated pane run `watch -n 3 -t "$HOME/.local/share/lamai-swarm/swarm dashboard"`. The snapshot prioritizes paused jobs, approvals and pending work. It shows recent events and durations without sending prompts, probing endpoints or exposing task text. Use `swarm list` for the complete queue. This requires no Herdr configuration changes.

### Configure from the terminal

```bash
swarm fallback
swarm fallback add second http://other:8080/v1 local-model
swarm fallback add proxy https://example.org/v1 remote-model --key-env GATEWAY_KEY
swarm fallback order reviewer second primary proxy
swarm workers reviewer
swarm probe
```

Replace sample values with your OpenAI-compatible base URLs and exact model IDs. The first add names the legacy route primary. Add appends to the default order only. Explicit role lists stay pinned until edited. Use `swarm fallback order default primary second` or `swarm fallback remove proxy` to change the default or remove a route everywhere. The previous configuration is backed up alongside routes.json. Only pass environment variable names, never actual keys. A fresh probe may incur charges if a cloud route is reached.

### Outages

If every route fails during a queued step, the command exits nonzero and keeps the original approval state. Future worker runs skip the job for 2, 5 and 15 minutes respectively. The fourth failure pauses it. Use `swarm retry ID` to reset the delay, or let the timer poll. Malformed plans, QA, interactive reviews and publication are never rescheduled by this policy. Timeouts may already have consumed provider capacity or incurred charges.

## Cloud allowance

Use `swarm cloud 0` to skip routes marked cloud, `swarm cloud 10` for ten cloud dispatches per UTC day across all jobs and probes, `swarm cloud` to inspect usage, and `swarm cloud unlimited` to remove the cap. No cloud backend is enabled by default. Once explicitly registered, cloud routes are uncapped unless you set a limit. Mark all paid endpoints as cloud. Each Pi invocation counts even if it fails. Internal provider retries, tokens and dollar charges are not observable here. This setting does not affect interactive Pi sessions or routes configured as local.

### Diagnosing a failed probe

Run `swarm workers probe` for the availability check, then `swarm probe` for actual inference. A local catalog entry only confirms that the model is advertised. The probe distinguishes endpoint configuration errors, HTTP status, invalid model lists, missing model IDs, inference process failures and unexpected replies. Diagnostics can include up to ten model identifiers but omit raw response bodies and Pi output. Review names before sharing. Only registered routes participate in failover.

## Automatic updates from alx PRs

For an existing managed installation, use the commands below. If the installed worker predates the update command, run `python3 -I update.py apply` from this source revision first. The updater can bootstrap from a worker whose bytes match an eligible PR head.

```bash
swarm update check                 # download eligible Git objects and show the candidate
swarm update apply                 # test and install now
swarm update enable                # user timer, first run in one minute, then every 30 minutes
swarm update status
journalctl --user -u lamai-swarm-update.service -n 40
swarm update disable
swarm update rollback              # disable timer and restore previous worker
```

This timer is separate from task execution. Enabling it authorizes automatic execution of code and tests from **unmerged** same-repository PRs opened by GitHub user alx. This trusts the PR author and the people allowed to push to those branches. Tests use a temporary home and a minimal environment, not a security sandbox. No GitHub token is required for public API and HTTPS Git access. Network errors and rate limits fail the run.

The updater uses a private bare Git cache. It ignores forks, drafts, other authors and closed unmerged PRs. It follows exact PR head commits (open or merged), not merge results. Only a fast-forward from the installed worker is allowed. A separate branch off an older revision cannot replace the stack. If eligible descendants diverge, use `swarm update check --pr NUMBER` then `swarm update apply --pr NUMBER` to choose a lineage. A squash, rebase or manual worker edit may require a deliberate manual upgrade.

The candidate must pass compilation, smoke and routing tests. The updater rechecks author, source and SHA after tests and takes worker.lock before atomic replacement. No job execution, model calls or checkout changes. Merge and remote deletion require the explicit --merge option. Only the single-file worker is auto-updated. The trusted updater and systemd configuration are maintained through manual installer upgrades. Rollback restores the executable only, not queue data or schema. The updater's own offline integration test is `python3 tests/updater.py`.

## Latency and routing

Run `swarm health` for local resource readings and recent timings. `swarm benchmark reviewer` automatically measures every local route for that role with a single READY prompt. Omit the role for developer. Cloud requires an explicit `--cloud` and respects the dispatch limit. With `swarm adaptive on`, the latest benchmark within six hours orders measured local slots by success then latency. Unmeasured slots and cloud remain fixed, and probes retain configured order. Run `swarm adaptive off` to restore fixed preferences. Benchmark response time does not measure coding quality.

## Find context at HEAD

Preview with `swarm discover "$PWD" "check programme metrics"`. Queue with `swarm explore "$PWD" "check programme metrics" --auto` or `swarm add` with the same arguments. Selection is recalculated at enqueue time. Explicit paths remain supported. Up to 80 filename-ranked source and documentation candidates are scored by keyword overlap, then up to six committed files fit within 28 KB. Hidden paths and common sensitive or generated files are skipped. Heuristics can miss secrets or relevant files. Use only trusted, nonsecret repos with --auto.

## Web research

`swarm research "Compare published claims" https://example.org/article` snapshots one to three explicit public HTTPS pages using curl and queues a read-only explorer report. Run the worker and inspect the report for URL and quote evidence. No search engine, browser session, redirects, model-selected URLs or credentials. Public IPv4 only, no query strings, maximum 512 KiB per page and 10,000 normalized characters per excerpt. Source text is untrusted and may reach configured inference providers. The worker verifies quoted text against the saved excerpt, not the underlying claim.

## Delegation

Use `swarm split ID` instead of approving a pending proposal to delegate 2–5 independent tasks. Inspect `swarm children ID`. The parent becomes delegated. Children inherit the original commit and a subset of selected files. Each development child needs fresh human approval. Overlapping developer paths and recursive splits are rejected. Research children produce reports only. Jobs run serially. Cancellation and merging are per child.

## Daily audits

Register `swarm audit daily "$PWD" "Identify regressions" README.md`. The next `swarm run` queues a read-only report, then repeats at 24-hour intervals while the existing worker timer runs. Each audit snapshots the named files at the current commit. Select only trusted files suitable for all configured explorer routes. Pending or paused audits suppress duplicates. Failed snapshots retry after an hour. Use `swarm audit`, `swarm audit remove ID` and `swarm briefing` for current status and the last 24 hours of reports. No messages are sent. The update timer is separate from the task timer.

## Learn from review decisions

Use `swarm learn 3 reject "Runtime type restrictions on numeric inputs"` or `swarm learn 3 accept "Test Decimal compatibility"`. Describe the practice itself. The command saves an attributed Avoid or Prefer note, without approving, rejecting or editing the job. New jobs receive the latest ten project notes. Use `swarm memory "$PWD"` to inspect and `swarm forget "$PWD" NOTE_ID` to remove. A reviewer's opinion alone never becomes a standing preference.

## Local Flask dashboard

Python venv support and a user systemd session are required. The optional service uses Waitress and installs Flask and Waitress in a dedicated environment. Run on the worker host:

```bash
swarm web allow "$HOME/swarm-playground"
swarm web enable
swarm web status
swarm web token
```

Run the SSH forwarding command printed by status on your workstation. Visit http://127.0.0.1:8765 and enter the token locally. The service binds to loopback, asks the OS for a free port, and tries to reuse it next time. Use status after restarting. Do not share the token, expose the service publicly or register untrusted repositories.

Overview, Processes, Jobs, New task and Diagnostics refresh every five seconds. Only the active swarm worker and direct children are shown. Task submission uses the installed CLI, registered roots and committed files. Web users cannot approve, run, deploy or publish jobs. New jobs need the task timer or a manual swarm run. Only share the reviewed diagnostics panel, not job details. Use `swarm web disable` to stop the service. Restart with `systemctl --user restart lamai-swarm-web.service` after worker updates. Test with `python3 tests/web.py` in a Flask 3.1 and Waitress 3 environment.

## Required GitHub Actions validation

New worker revisions via the updater (manual apply and automatic polling) must have a successful completed **Swarm validation** pull_request workflow for this repository, PR number and exact head SHA. The latest matching run wins. Missing, stale, pending, skipped, cancelled, failed or inaccessible validation blocks activation. The updater pins the workflow file digest, runs local regression tests, then checks the PR identity and run ID/attempt again. Updating the workflow definition requires reviewing and manually refreshing the trusted updater digest. No bypass flag. This is an installation gate, independent of GitHub branch protection. Direct manual file installs and restoring a local backup do not use this gate.

Older updater helpers must be replaced explicitly before resuming the timer. Stop the previous timer and any running update service. From a trusted copy of this revision, use the following for an already managed worker. This replaces only the helper before it validates and installs the new worker.

```bash
D="$HOME/.local/share/lamai-swarm"
install -m 700 update.py "$D/update.py.new"
mv -f "$D/update.py.new" "$D/update.py"
python3 -I "$D/update.py" apply
```

If validation is pending, wait for the workflow to finish and retry. After success, use `swarm update enable`. This gate does not require the prior stacked PRs to have their own runs. CI tests the cumulative candidate.

### Dashboard dependency recovery

If web-env already contains Python but lacks pip, rerun `swarm web enable`. It reuses that environment and uses `uv pip install --python` when uv is on PATH. Otherwise it attempts `ensurepip` in the virtual environment. On Debian or Ubuntu with neither available, install uv or the python3-venv package matching /usr/bin/python3. Flask and Waitress must import in the service interpreter before restart. No global pip installation is needed.

## Merge on the worker after validation

For an existing installation, first replace the trusted update.py helper as described above. Use the same user whose GitHub CLI is authenticated on the worker. Check `gh auth status --hostname github.com`. This feature targets only alx/swarm-agents.

```bash
swarm update apply --pr 25 --merge   # one-time validation, merge and cleanup
swarm update enable --merge          # persist merge mode in the 30-minute timer
swarm update status
journalctl --user -u lamai-swarm-update.service -n 40
```

With this option, open candidates must target main directly and contain current main. Future PRs should start from up-to-date main. The cumulative bootstrap PR includes its ancestor stack. No automatic retargeting or blanket branch deletion. Divergent heads require explicit selection. The timer only processes the selected eligible candidate.

After required Actions and local tests pass, the updater locks the worker, rechecks identity, base, clean merge state and validation attempt, and uses the authenticated gh API to request a merge commit pinned to the tested head. It never requests admin override. After confirmation it installs the worker. Remote branch deletion requires the merged head to be present in main, an unchanged unprotected branch, and no open PR depending on or reusing it. Git uses gh as the credential helper and an exact SHA lease. No local branch is removed. Failures after merge cannot undo the remote merge. Check the journal for a retained branch or installation failure. Local rollback does not revert GitHub history.

Use `swarm update enable` without the flag to restore installation-only polling, or `swarm update disable` to stop the timer. Interactive apply needs its own --merge flag. An updated worker does not replace the trusted helper. The service must have access to the user's gh credentials and appropriate repository permissions. Never put tokens in a unit file.

### Validation logs

The trusted helper prints one result per test suite. Full stdout and stderr, including deliberate negative tests, stay under ~/.local/share/lamai-swarm/validation-logs/ for the last ten attempts. Treat those logs as private. Worker auto-updates do not replace update.py. Refresh the helper manually after reviewing a change to it.

Deployments shows the installed candidate and up to 50 installs or rollbacks recorded since updating the trusted helper.

Backends checks local model listings while the tab is visible. Cloud credentials and inference are never exercised by this view.

Select a pending job in Jobs to approve its plan, cancel it or request revisions. Only registered projects qualify. The CLI rechecks the displayed job under the worker lock.

Routing can reorder existing backend aliases and toggle adaptive routing. Register new URLs and credential references over SSH with swarm fallback add.

After swarm probe and ./install.sh --enable-timer, use swarm automation status|pause|resume or Automation in the console. Pause persists by disabling the managed task timer. Active runs and update checks continue.

swarm stats and Performance summarize the latest 2,000 timed attempts by role and backend. The nearest-rank p95 includes failures. Response rates measure transport reliability separately from verdicts.

Use swarm compare "How do the charts load data?" ~/project-a ~/project-b or the Compare tab. The explorer receives matching committed text from two to four trusted projects together. Check the explorer route before combining private code. Reports require exact citations from each project and include pinned revisions. No edits are scheduled.

After deployment refresh the separately trusted update.py manually and restart lamai-swarm-web.service. On an already installed worker, merge mode rechecks an apparently open PR via gh to handle stale public status after a merge.

### providers

`providers discover | models PROVIDER | import ALIAS PROVIDER MODEL`

Discovery lists Pi catalog entries, without validating access. Import creates an unused cloud alias. For built-in providers such as DeepInfra, only the selected API key record enters a temporary private agent directory. Extension-only providers, OAuth refresh and shell credentials are unsupported. Set a cloud limit before assigning the alias with fallback order. Use only nonsecret committed context.

### circuits

`circuits [ROLE]`

Two consecutive failed timed attempts within 90 seconds suppress the provider/model across roles. Explicit probes and benchmarks bypass the cooldown. If all routes are cooling down the existing queue retry policy applies.

### pressure

`pressure [on|off]`

Enable to defer swarm run, including manual steps, below 2 GiB available memory or 10 GiB disk, at CPU some PSI ≥35% or memory full PSI ≥5% over 60s, or if metrics are missing. The next invocation rechecks automatically. Disabled initially.

### specialist

`specialist ROLE [set "instructions"|reset]`

Profiles apply to planner, developer, explorer, reviewer and repair. Use swarm fallback order ROLE ALIAS ... to pair instructions with preferred models. Skills do not grant new execution permissions.

### parallel

`parallel [1..4]`

The default is one step. With parallel 2 or higher, each invocation handles one job per distinct repository from the first 100 eligible rows. Local calls serialize per configured host string. All cloud calls share one slot. Configure distinct role orders for separate GPUs. Use consistent host names. Parallel mode is Linux CLI only.

### budget

`budget [DAILY_CENTS RESERVE_CENTS|off]`

Opt in with swarm budget 100 10 for a daily USD 1 reservation budget and 10 cents per attempt. Requires Pi JSON mode. The larger of the reservation and rounded Pi-reported cost counts, including reservations for failed calls. Unknown usage stays unknown. Actual charges can exceed reservations and Pi prices may be stale or zero. Set provider-side caps for strict spending control. The separate cloud dispatch limit still applies.

### issue

`issue REPO NUMBER FILE ...`

Use the authenticated gh CLI to import one open issue per commit from the local origin. Selected committed files and issue text enter the explorer context. Inspect issue contents for secrets first. No remote writes or automatic implementation.

Deployments accepts typed UPDATE to trigger the managed service with its existing merge policy, or ROLLBACK to invoke the trusted helper. Rollback disables the update timer and restores worker code only. Check the user journal and restart the web service after a change.

### campaign

`campaign [create NAME "task" REPO FILE [REPO FILE ...] | pause|resume|remove NAME]`

Group up to eight repository and committed file pairs under one daily maintenance question. Each repository produces a separate read-only report via the existing audit scheduler. Pause and remove affect future schedules only. Enable scheduled runs separately.

### independent

`independent [on|off]`

When enabled, review and verify require an eligible reviewer whose model ID differs from every recorded developer or repair response on the job. Unknown authorship blocks review. Different aliases for the same underlying weights cannot be detected. Configure the reviewer order first. Existing human approval requirements remain.

### calibrate

`calibrate ROLE [--apply]`

Run a local synthetic JSON reproduction test per configured role alias. The fastest correct local response wins the earliest local slot. Failed models remain fallbacks. Cloud aliases stay fixed and are never benchmarked here. Use --apply to save the resulting role order. This measures formatting and latency only. Disable adaptive routing if you want fixed rankings.

### nodes

`nodes [register NAME BASE_URL MODEL | ping | watch | status]`

Register a trusted local OpenAI-compatible base URL after verifying the model ID. Registration leaves routing unchanged. Run swarm nodes watch in a persistent Herdr session to poll local model listings every 60 seconds. A heartbeat becomes stale after 150 seconds. No inference or cloud calls. The Backends tab displays these samples separately from its own on-demand listing checks. Use fallback remove NAME to unregister.

### Switch fami-1 to Inkling UD-Q2_K_XL

On fami-1 run bash fami-start.sh --prepare. This checks port 8083, clones PolyStrata into ~/PolyStrata/PolyStrata if missing and runs interactive setup for Inkling UD-Q2_K_XL. Weights go under ~/Documents/models/ by default. Override with an absolute INKLING_MODELS_DIR before preparation. This avoids the small /tmp RAM filesystem on fami. Expect model downloads and potential dependency installation. Docker retains port 8080. The retired installation stays untouched.

Run bash fami-start.sh --enable to start the existing service and enable it after the health and model checks pass. On lamai270 verify key-based SSH login to alx@100.116.97.99, then run bash fami-connect.sh. This forwards local 18082 to fami loopback 8083 using the managed user service. A generic strata alias requires Inkling in the health response. A direct Pi probe must succeed before the fami route is replaced.

For rollback run bash fami-start.sh --ornith on fami, followed by bash fami-connect.sh --ornith on lamai270. This disables PolyStrata and restores the original Tailscale listener. Restrict its port to trusted clients.

### service

`service heartbeat|inkling enable|disable|status`

Heartbeat checks local models every minute. The Inkling service maintains a loopback-only SSH tunnel from lamai270 to fami. Enable it after verifying SSH key login. Units run under the user manager and start on login. Restart heartbeat after worker updates.

Local routes reserve 2,560 tokens for instructions and output and estimate one token per UTF-8 input byte. This deliberately conservative estimate can skip prompts that would fit. If no window is advertised the default is 8,192. Existing cloud routing and spending policies apply to fallback calls.

Processes polls the active parallel slots every five seconds. Each row identifies the job, current role, attempted backend and elapsed seconds for the stage.

### gpu

`gpu [add ALIAS USER@HOST | remove ALIAS]`

Register only trusted SSH destinations with working key authentication. Example: swarm gpu add fami alx@100.116.97.99. Run swarm nodes ping or enable the heartbeat service. Backends shows numeric samples without SSH account names.

Parallel children try idle local hosts in configured order, then wait for occupied local slots before moving to a later cloud fallback. An occupied slot does not count as a failed inference.

### deepinfra

`deepinfra [ROLE MODEL [--apply]]`

Run swarm deepinfra to list supported IDs. Set swarm cloud and swarm budget first. Preview a role and model, then explicitly append --apply to add the last fallback. Use only nonsecret context. The wizard never sends a paid probe or changes global defaults. Caps can still be changed separately.

### quality

`quality ROLE`

One synthetic arithmetic bug is evaluated against role-specific expected fields. Scores measure this small fixture only. Inspect swarm metrics for latency and swarm quality for correctness. This command never changes routing.

### depends

`depends [JOB [PREREQUISITE ... | clear | complete]]`

Use swarm depends 7 3 4 to wait for both prerequisites. Research reports automatically satisfy the gate. Use swarm depends 3 complete after human acceptance of reviewed work. This marks it completed without committing or merging. Cancelled or paused prerequisites stay blocking until cleared. Dependencies control timing only. Jobs retain their original snapshots.

### council

`council ID [show]`

The first two distinct local reviewer models vote and, on disagreement, each receives the other critique for one additional round. The stored result is advisory, never an approval or a QA pass. Re-run after edits to refresh the saved report.

### knowledge

`knowledge "query" [REPO ...]`

Search up to 2,000 notes and 500 report summaries, ranked by distinct matching terms. Returns at most ten local excerpts. No source context is copied to another project or provider automatically.

### onboard

`onboard REPO [--register]`

Preview the committed file inventory, detected stacks and suggested context. Append --register only for trusted projects you want available to the dashboard. Review suggestions before sending them to any model.

QA selects Python unittest for top-level Python modules, node --test for files ending in .test.js or .spec.js (also cjs/mjs), or Hugo for selected site configs. Include the required layouts and inputs. A Hugo build must produce index.html. Dependencies must already be available offline. Prepare local images once:

    docker pull node:22-slim
    docker build -t lamai-hugo:local - <<'EOF'
    FROM debian:trixie-slim
    RUN apt-get update && apt-get install -y --no-install-recommends hugo tar
    EOF


### watchpr

`watchpr REPO NUMBER [--propose FILE ...]`

Poll the PR head once per invocation using GitHub check runs. For repeated inspection use watch -n 120 swarm watchpr REPO NUMBER. Supplying --propose with explicit committed files queues a plan once for a failing head with no pending checks. Requires a local checkout of the exact PR head. No automatic checkout, remote writes, raw CI logs or merges.

### manager

`manager [on|off|briefing]`

Opt in with swarm manager on. Each swarm run considers fresh reports from active named campaigns at unchanged HEADs. It queues at most one plan per repository per UTC day from the first proposed experiment, subject to normal approval. The task timer must be running for unattended work. Daily JSON snapshots stay local in the worker directory and can include private summaries. The Daily briefing tab and swarm manager briefing provide a live view even when disabled. Turning it off leaves existing jobs intact.

### timing

`timing [on|off]`

Enable for local routes supporting Pi JSON mode. First text measures wall time from Pi launch to its first visible text delta. Output tokens per second uses reported output divided by full process duration, including prompt processing. Missing fields remain null. Cloud accounting remains separate.

### sentinel

`sentinel [MINUTES|off]`

On idle swarm run invocations, test one rotating local role after the selected interval. Requires periodic runs for unattended operation. Off by default. Scores are synthetic fixtures and never trigger a model change.

### identity

`identity [create ROLE NAME "style" | use ROLE NAME | reset ROLE]`

Named identities persist across CLI invocations and layer on top of existing specialist guidelines. One active personality per role. No identity gets tool access or extra permissions.

### transcripts

`transcripts [on|off|clear]`

Opt in only for trusted projects. The dashboard polls completed text replies, including council critiques. No prompt or hidden reasoning fields are captured. Responses can contain private code. Up to 500 replies of 8,000 characters are stored locally. Turning off recording preserves history until clear.

### brainstorm

`brainstorm "question" | brainstorm show ID`

Two distinct local explorer models each propose an idea, then critique the other suggestion. Four calls per session. The report stays local and creates no actionable jobs.

### missions

`missions start|daily REPO MANIFEST | missions run|show ID`

Use absolute paths. Start prints a batch ID after validating all committed inputs at one revision. Run processes only its eligible exploration jobs in parallel waves, including within one repository. Show prints each report. Daily instead registers recurring read-only audits for normal queue runs using fresh commits. It never schedules implementation. The bundled airbus-missions.json covers classification, product research and site deployment.

### synthesize

`synthesize BATCH [show]`

After all batch reports complete, synthesize their summaries and up to three excerpts each. Source IDs combine job ID and zero-based evidence index. Quotes are checked against the pinned files. Citation validity does not establish that a conclusion is correct. Use show to read the last successful synthesis without invoking a model.

### architecture

`architecture REPO`

Summarize eligible files by top-level component. Show inferred Python and JS/TS import edges for committed files up to 96 KB. Dynamic imports, external packages, aliases and generated code may be omitted. No project code runs.

### index

`index REPO [find "terms"|clear]`

Index selected committed files on demand. Only changed blobs are read on subsequent runs. Search uses the last index until refreshed. Paths, Git IDs and word counts can contain private information. Use clear to remove them from the active database.

### semantic

`semantic REPO "query"`

Distributional search expands literal matches through terms shared with neighboring files in this repository. No external API or downloaded embeddings. Unseen vocabulary cannot be inferred. The output shows direct and related words so you can inspect why files ranked.

### scores

`scores [JOB ROLE good|bad | on | off]`

Rate the latest successful response for a job and role. Re-rating updates that response. The smoothed positive fraction adds one positive and one negative prior. Enabling learning reorders only local models with three or more human votes for the role. Cloud and unmeasured slots remain fixed.

### delegate

`delegate [ROUTINE_ALIAS COMPLEX_ALIAS | off | inspect JOB]`

Optional example: swarm delegate fami primary. An 18,000-byte prompt, four files or designated risk terms classify work as complex. Inspection uses the saved context; the actual request includes instructions. Policy takes precedence over learned ranking but only among eligible local choices. Disable to restore role ranking.

### backlog

`backlog [on|off|JOB WEIGHT]`

Preview eligible work in recommended order, even while disabled. One point per hour since the earliest job event, ten for approval, three per dependent up to fifteen, plus a manual weight. Enable to schedule by score. Disabled keeps FIFO. The current top 100 are considered per invocation.

### priorities

`priorities`

The Priorities tab recommends actions from job states, node health, outstanding reports and eligible work. Run swarm priorities for the same local summary. It never invokes a model or schedules edits.

### Toulouse research quick start

From the updated swarm-agents checkout, run bash airbus-research.sh ~/toulouse-airbus-tracker. Supply the actual repository root if different. The launcher submits three independent questions from airbus-missions.json with fixed committed files, then runs this batch only. It never starts recurring jobs or invokes deployment scripts. Use swarm missions show ID for results and swarm synthesize ID for an optional fourth inference. To avoid duplicates, resume an existing batch with swarm missions run ID. For a paused job inspect swarm show JOB and correct the problem before swarm retry JOB.

The three questions use the same local HEAD. They cover classification errors, missing indicators, and deployment or chart risks. This is snapshot research, without live ADS-B ingestion, user interviews or browser measurements. Only selected evidence is supplied. Inspect the explorer order before running on private data. No paid provider is added by this release.

### Recover an interrupted research batch

Run `swarm missions diagnose 4` for job states and validation reasons. This reads retained replies locally and never prints task text, excerpts or raw model output. A filtered, truncated or missing reply cannot establish the original failure. New attempts also record validation codes in job history.

Run `swarm missions resume 4` to requeue only paused exploration jobs from that batch, then run eligible exploration work while preserving finished reports. Existing dependencies and resource checks still apply. The model may retry using numbered source lines when they fit the prompt budget. The worker copies each selected line from the pinned snapshot and verifies all quotes. A valid reference cannot establish whether the inference is correct.

After all reports finish, use `swarm synthesize 4`. Avoid starting the launcher again for an existing batch.

## Research reliability

Explorers request numbered source lines immediately when the expanded snapshot fits. Large inputs retain the strict quote format.

`swarm missions validation ID` counts explorer replies and recorded rejection reasons per model. Missing historical validation events do not prove success.

`swarm missions check ID` requests a second opinion on each completed report from a different configured reviewer model. Results are cached by report digest. No independent route means no verdict. A model opinion still needs human review.

`swarm missions expand JOB FILE ...` selects referenced files from your explicit list of nonsecret paths. It queues a separate follow-up batch at the original Git revision. Existing reports stay unchanged. Only regular, bounded text files are eligible.

`swarm missions conflicts ID` runs a reviewer on bounded report excerpts and saves potential contradictions between different jobs. Each pair must cite both reports. An empty list means no conflict was flagged in the sample.

`swarm missions confidence ID` gives one point each for verified quotes, multiple files, peer support and a completed conflict scan without a flag. Disputes or conflicts force zero. This measures review coverage, not probability. Research checks use the explorer as author even with independent code review enabled.

`swarm missions proposals ID` previews untrusted action text and its stable key. After review use `swarm missions propose ID KEY FILE ...` with existing nonsecret paths. This queues planning once per proposal at an unchanged HEAD. Inspect the resulting plan before approval. No automatic edits or pushes.

The Priorities tab shows the last 50 mission events in UTC. `swarm missions timeline ID` returns chronological metadata for one batch without prompts or replies. Restart the web service after upgrading.

`swarm missions usage ID` aggregates timed explorer and peer reviewer calls including retries. Times are cumulative backend milliseconds, not wall time. Enable `swarm timing on` before future local runs for measured output tokens. Missing usage remains null. Batch-level synthesis and conflict scans are separate.

`swarm missions export ID > report.md` writes Markdown to stdout. Use `umask 077` first. Reports include private source excerpts. Keep them local. Generated text is rendered as indented code blocks.

`swarm missions repeat ID on` opts a completed batch into daily snapshots of the same paths at current HEAD on `swarm run`. Requires regular runs or the existing automation timer. Review paths for future secrets first. Unfinished runs block repeats. `swarm missions repeats` lists root and latest IDs. Use `swarm missions repeat ROOT off` to stop future batches. `swarm missions changes NEW_ID` compares evidence and summary text against the previous batch. Text differences can reflect model variability.

`swarm manager backlog ID` ranks unqueued synthesis items by review readiness. Disputed or conflicting claims come first for investigation. Missing checks need review. The remaining items are planning candidates. Rank reflects evidence, not business impact. All items including factual observations require manual selection. No changes are queued by the manager backlog command.

`swarm manager backlog ID` now reaches the ranking handler. `swarm missions recheck ID` retries only insufficient excerpt reviews once with up to 24 KB of pinned source context shared across files, via configured reviewer routes. Long files may be partial. Valid results replace cached opinions, leaving reports intact. `swarm missions conflicts ID` remains a separate scan.

`swarm missions conflicts ID` uses the reviewer route for batch comparison even with independent code review enabled. Either report author may compare the batch. Individual peer checks still exclude their author, and code review still requires developer history when enabled. Invalid comparison output gets one retry. A failed scan leaves any previous scan intact.

## Claim review

Expanded reviews size their source text after backend selection. Local calls reserve 2,560 tokens using a conservative byte estimate and retain the existing 48 KB prompt ceiling. Cloud routes without live window metadata use a 32K estimate. Each fallback gets a fresh budget.

`swarm missions sources JOB` inventories pinned evidence with byte counts and hashes. Claim checks request complete snapshots. A route that cannot fit all files is skipped. Individual report rechecks still allow clearly marked excerpts. No working tree or new file is read.

`swarm missions claims ID` enumerates verbatim sentence and clause candidates from each summary and experiment. Keys include the job and report digest. Segmentation is deterministic and may keep compound statements together. No model call is made.

`swarm missions verify-claims ID` checks up to six claims per reviewer call, excluding the originating explorer model. It caches valid groups and resumes on rerun. Verdicts are model opinions. Supported and disputed claims require exact pinned quotations. Inspect results with `swarm missions claims ID`. Large input may require a smaller follow-up mission.

Claim type is a deterministic language heuristic. Experiment entries and suggestion phrases are proposals. Uncertain statements are hypotheses. Only factual candidates are sent to the verifier. Inspect classifications before use.

`swarm missions correct ID` asks the explorer to rewrite disputed claims individually. Each replacement must cite a pinned excerpt. The original remains intact. Replacements await separate review. Calls are cached and can resume.

Conflict scans now cover up to twelve citations per report, prioritizing file diversity within a shared budget. `swarm missions scans ID` shows the last scan attempts and backend metadata. Failed retries leave the prior successful scan intact.

`swarm missions converge ID [1|2]` verifies unchecked facts and attempts up to that many total corrections per disputed claim, including previous runs. Insufficient evidence, repeated wording or the round limit stops revision. `swarm missions findings ID` reads the saved results. No project edits. This can make several calls per disputed claim.

`swarm missions anomalies ID` flags measured output of at least 40,000 tokens or twice the median among fully measured jobs when at least three are available. Partial usage is marked separately. These thresholds are diagnostics only. Counters include retries and review calls.

The Priorities tab summarizes the ten latest batches without showing source text or reviewer commentary. Corrected claims count once under the latest verdict. Restart the web service after updating.

`swarm missions spec BATCH KEY "change" "acceptance test" FILE ...` uses a current supported key from `findings`, including a verified revision. Select files already pinned by that mission. The preview binds the request, test, source quote, scope and base to a token. Review it before queuing. Verify factual relevance manually. `swarm missions specs BATCH` lists previews.

`swarm missions approve-spec TOKEN` queues one planning job after checking the selected files against the unchanged source revision. Run `swarm run`, inspect `swarm show JOB`, then `swarm approve JOB` and `swarm run` to implement. Review the diff, test and commit one scoped change manually. Only `swarm draft JOB main --push` publishes a draft. For spec jobs this reruns existing QA and reviewer checks before pushing the exact commit. Unsupported QA profiles stop publication. No automatic push or merge of project changes.

For an existing batch, inspect `swarm missions claims 4`, then run `swarm missions converge 4 1` and `swarm missions findings 4`. Export again for an appended claim review section. The original summary, manager backlog and report-level scores remain historical assessments. Claim confidence is categorical. Verified quotations prove text membership only. Always check that they actually support the interpretation.
