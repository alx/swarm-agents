#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export HOME=$(mktemp -d)
trap 'rm -rf "$HOME"' EXIT
export PATH="$HOME:$PATH" SWARM_PROVIDER=gpu-host GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME/.pi/agent"
echo '{"providers":{"gpu-host":{"baseUrl":"http://gpu-host:8081/v1"}}}' > "$HOME/.pi/agent/models.json"
printf '#!/bin/sh\nexit 1\n' > "$HOME/pi"
chmod +x "$HOME/pi"
./install.sh --install
s=$HOME/.local/share/lamai-swarm/swarm
r=$HOME/repo
git init -q "$r"
echo old > "$r/a.txt"
git -C "$r" add .
git -C "$r" -c user.email=test@example.com -c user.name=test commit -qm init
"$s" add "$r" change a.txt
./install.sh --upgrade
"$s" list | grep '1 queued'
if "$s" approve 1; then exit 1; fi
# Replace only the inference boundary inside the disposable installation.
python3 - "$s" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text()
p.write_text(s[:s.index('def ask(')]+'def ask(prompt, role=None): return os.environ["ANSWER"]\n'+s[s.index('def save('):])
PY
if ANSWER='Tool result: fake' "$s" run; then exit 1; fi
"$s" list | grep paused-queued
"$s" replan 1
ANSWER='{"path":"a.txt","evidence":"old","diagnosis":"Old value present","changes":["Replace old with new"],"tests":["Check file contains new"]}' "$s" run
"$s" approve 1
if ANSWER='[{"path":"../outside","old":"old","new":"new"}]' "$s" run; then exit 1; fi
"$s" retry 1
ANSWER='[{"path":"a.txt","old":"old","new":"new"}]' "$s" run
grep -qx old "$r/a.txt"
grep -qx new "$HOME"/repo-*/a.txt
"$s" list | grep '1 review'
ANSWER='{"findings":[{"severity":"major","description":"Missing compatibility test"}]}' "$s" review 1 | grep revise
"$s" diff 1 | grep '^+new'
"$s" add "$r" change a.txt
ANSWER='{"path":"a.txt","evidence":"old","diagnosis":"Old value present","changes":["Replace old with new"],"tests":["Check file contains new"]}' "$s" run
"$s" feedback 2 "Keep the original behavior"
"$s" show 2 | grep 'Keep the original behavior'
if "$s" approve 2; then exit 1; fi
if "$s" qa 1; then exit 1; fi
"$s" cancel 2
echo 'value = 1' > "$r/module.py"
echo 'import unittest, module
class Tests(unittest.TestCase):
    def test_value(self):
        self.assertEqual(module.value, 2)' > "$r/test_module.py"
git -C "$r" add .
git -C "$r" -c user.email=test@example.com -c user.name=test commit -qm fixture
"$s" add "$r" update module.py test_module.py
ANSWER='{"path":"module.py","evidence":"value = 1","diagnosis":"Incorrect value","changes":["Use value two"],"tests":["Verify value"]}' "$s" run
"$s" approve 3
ANSWER='[{"path":"module.py","old":"value = 1","new":"value = 2"}]' "$s" run
# Run only our own fixture through the exact unittest bootstrap.
cat > "$HOME/docker" <<'PY'
#!/usr/bin/python3
import sys,tempfile,subprocess
assert {'--network=none','--read-only','--cap-drop=ALL','--pull=never'} <= set(sys.argv)
with tempfile.TemporaryDirectory() as work:
    sys.exit(subprocess.call([sys.executable,'-B','-c',sys.argv[-1]],cwd=work))
PY
chmod +x "$HOME/docker"
"$s" qa 3
for f in "$HOME"/repo-lamai-job-3-*/module.py; do echo "value = 3" > "$f"; done
if "$s" qa 3 2>/dev/null; then exit 1; fi

# Reviewer output may be fenced or malformed. Never accept embedded verdicts.
ANSWER=$'```json\n{"findings":[]}\n```' "$s" review 1 | grep accept
for bad in 'private-fragment {"findings":[]}' '{"verdict":"revise","findings":[]}'; do
    if ANSWER="$bad" "$s" review 1 > "$HOME/out" 2> "$HOME/error"; then exit 1; fi
    grep -q 'No verdict' "$HOME/error"
    ! grep -q private-fragment "$HOME/error" || exit 1
    test ! -s "$HOME/out"
done
sed -i 's/def ask(prompt, role=None): return os.environ\["ANSWER"\]/def ask(prompt, role=None): return os.environ.pop("FIRST",os.environ["ANSWER"])/' "$s"
FIRST='invalid' ANSWER='{"findings":[{"severity":"major","description":"Regression"}]}' "$s" review 1 | grep Regression
"$s" list | grep '1 review'
ANSWER='{"findings":[{"severity":"minor","description":"wording"}]}' "$s" review 1 | grep accept_with_suggestions
ANSWER='{"findings":[{"severity":"critical","description":"data loss"}]}' "$s" review 1 | grep human_review
"$s" history 1 | grep '"outcome": "human_review"'
"$s" metrics | grep '"outcome": "pass"'
# A broken source file must be repaired in memory, never over the user's edits.
FIRST='[{"path":"module.py","old":"3","new":"2"}]' ANSWER='{"findings":[]}' "$s" verify 3 --repairs 1
grep -qx 'value = 3' "$HOME"/repo-lamai-job-3-*/module.py
grep -q '^+value = 2' "$HOME"/.local/share/lamai-swarm/job-3-*.patch
if ANSWER='[]' "$s" verify 3 --repairs 3; then exit 1; fi
if ANSWER='[{"path":"test_module.py","old":"2","new":"3"}]' "$s" verify 3 --repairs 1; then exit 1; fi
echo 'Prefer unittest' > "$HOME/guide.md"
"$s" profile "$r" "$HOME/guide.md"
"$s" remember "$r" 'Preserve older interfaces'
"$s" add "$r" extend module.py
"$s" forget "$r" 1
"$s" profile "$r" --clear
"$s" show 4 | grep 'Preserve older interfaces'
"$s" show 4 | grep 'Prefer unittest'
test "$("$s" memory "$r")" = '{}'
"$s" cancel 4
"$s" explore "$r" 'What could improve?' module.py
if ANSWER='{"summary":"Idea","evidence":[{"path":"module.py","quote":"missing"}],"uncertainties":[],"experiments":["benchmark"]}' "$s" run; then exit 1; fi
"$s" retry 5
ANSWER='{"summary":"Idea","evidence":[{"path":"module.py","quote":"value = 1"}],"uncertainties":[],"experiments":["benchmark"]}' "$s" run
"$s" show 5 | grep benchmark
if "$s" approve 5; then exit 1; fi
if "$s" replan 5; then exit 1; fi
"$s" dashboard > "$HOME/dashboard"
grep 'RECENT ACTIVITY' "$HOME/dashboard"
grep 'report' "$HOME/dashboard"
if grep -E 'benchmark|What could improve|private-fragment' "$HOME/dashboard"; then exit 1; fi
echo 'def widget(): pass' > "$r/widget.py"
echo 'widget' > "$r/secrets.py"
echo 'api_key = "private"' > "$r/widget_config.py"
git -C "$r" add .
git -C "$r" -c user.email=test@example.com -c user.name=test commit -qm discovery
echo changed > "$r/widget.py"
"$s" discover "$r" widget > "$HOME/selection"
grep 'widget.py' "$HOME/selection"
if grep -E 'secrets|config' "$HOME/selection"; then exit 1; fi
"$s" explore "$r" widget --auto
ANSWER='{"summary":"Idea","evidence":[{"path":"widget.py","quote":"def widget"}],"uncertainties":[],"experiments":["measure"]}' "$s" run
"$s" show 6 | grep measure
python3 -B tests/features.py
"$s" audit daily "$r" 'Inspect module' module.py
ANSWER='{"summary":"daily report","evidence":[{"path":"module.py","quote":"value = 1"}],"uncertainties":[],"experiments":["measure"]}' "$s" run
"$s" briefing | grep 'daily report'
"$s" run | grep 'Queue idle'
"$s" audit remove 1
test -z "$("$s" audit)"
"$s" learn 3 reject "Enforcing numeric types at runtime"
"$s" learn 3 reject "Enforcing numeric types at runtime" | grep 'Already learned'
"$s" learn 3 accept "Check existing tests before edits"
"$s" add "$r" update module.py
"$s" show 8 | grep 'Avoid: Enforcing'
"$s" show 8 | grep 'Prefer: Check'
"$s" list | grep '3 review'
"$s" cancel 8
