#!/bin/bash
# Run ON THE POD to switch the avatar to another version of the code for an A/B comparison, then restart it:
#   bash /workspace/Ditto-Viraone-Live-Avatar-streaming/deploy/runpod/use_version.sh 57c8692   # Thursday's version
#   bash /workspace/Ditto-Viraone-Live-Avatar-streaming/deploy/runpod/use_version.sh main      # the current version
# chatbot/.env (keys, limits, SPEAKERPHONE_SAFE_MODE) is not in git, so it stays. The knowledge base is re-indexed,
# because versions differ in it. Calls in progress end when start.sh restarts everything (about 3 minutes).
set -euo pipefail
VERSION="${1:?usage: use_version.sh <git commit or branch, e.g. 57c8692 or main>}"
REPO=/workspace/Ditto-Viraone-Live-Avatar-streaming
cd "$REPO"
git fetch -q origin
if [ "$VERSION" = "main" ]; then
  git checkout -q main && git pull -q origin main
else
  git checkout -q "$VERSION"
fi
echo "now on: $(git log --oneline -1)"
cd chatbot
# The running chatbot holds the embedded Qdrant lock, so indexing fails while it runs. Stop it first.
echo "== stopping the chatbot so the knowledge base can be re-indexed (calls in progress end now)"
pkill -f "main.py web" 2>/dev/null || true
for _ in $(seq 1 20); do pgrep -f "main.py web" > /dev/null || break; sleep 1; done
pkill -9 -f "main.py web" 2>/dev/null || true
if ! INDEX_OUT=$(/workspace/venv-chatbot/bin/python main.py index-knowledge 2>&1); then
  echo "re-indexing FAILED, nothing was restarted:"; echo "$INDEX_OUT" | tail -20; exit 1
fi
echo "$INDEX_OUT" | grep -i indexed || true
bash "$REPO/deploy/runpod/start.sh"
