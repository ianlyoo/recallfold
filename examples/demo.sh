#!/usr/bin/env bash
# 30-second tour: a reversed decision, a Korean query typed with other spacing, an excerpt and a whole read.
# Run after `docker compose up -d && recallfold init`. Writes into the scope "demo" only.
set -euo pipefail
rf() { recallfold "$@"; }

old=$(rf remember "Decision: the job queue runs on Postgres (SKIP LOCKED); no new infrastructure for now." \
        --kind decision --scope demo --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
new=$(rf remember "Decision: the job queue moves from Postgres to SQS after the March backlog incident." \
        --kind decision --scope demo --supersedes "$old" --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
rf remember "빌드서버에서 야간 테스트를 돌린다. 테스트 캐시는 /var/cache/build 에 있다." --scope demo >/dev/null
rf remember "Incident write-up: $(printf 'context line. %.0s' {1..40}) The fix was to cap the batch at 500 rows." --scope demo >/dev/null

echo "== search: job queue      (the old decision is still found, marked and ranked below the new one)"
rf search "job queue" --scope demo
echo "== search: SKIP LOCKED    (words only the old decision has; its replacement comes along, just above it)"
rf search "SKIP LOCKED" --scope demo
echo "== search: 빌드 서버 테스트  (typed with a space; the note says 빌드서버)"
rf search "빌드 서버 테스트" --scope demo
echo "== search: batch fix      (a long note comes back as a 120-character excerpt...)"
rf search "batch fix" --scope demo
echo "== read $old              (...and read gives any memory whole)"
rf read "$old"
