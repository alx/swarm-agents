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
