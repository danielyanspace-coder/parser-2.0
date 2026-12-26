#!/bin/sh
# Requires bundled pgserver/redislite dev packages; test-only loopback processes.
set -eu
ROOT=$(mktemp -d)
PG_BIN=$(python -c 'import pathlib,pgserver; print(pathlib.Path(pgserver.__file__).parent / "pginstall/bin")')
REDIS_BIN=$(python -c 'import pathlib,redislite; print(pathlib.Path(redislite.__file__).parent / "bin/redis-server")')
PG_PID= REDIS_PID=
cleanup() { if [ -n "$PG_PID" ]; then kill "$PG_PID" 2>/dev/null || true; wait "$PG_PID" 2>/dev/null || true; fi; if [ -n "$REDIS_PID" ]; then kill "$REDIS_PID" 2>/dev/null || true; wait "$REDIS_PID" 2>/dev/null || true; fi; rm -rf "$ROOT"; }
trap cleanup EXIT INT TERM
"$PG_BIN/initdb" -D "$ROOT/pg" -A trust -U fixture_test > "$ROOT/init.log"
"$PG_BIN/postgres" -D "$ROOT/pg" -h 127.0.0.1 -k '' -p 55439 > "$ROOT/pg.log" 2>&1 & PG_PID=$!
"$REDIS_BIN" --bind 127.0.0.1 --port 56389 --save '' --appendonly no --protected-mode yes > "$ROOT/redis.log" 2>&1 & REDIS_PID=$!
for i in 1 2 3 4 5; do "$PG_BIN/pg_isready" -h 127.0.0.1 -p 55439 -U fixture_test && break; sleep 1; done
"$PG_BIN/createdb" -h 127.0.0.1 -p 55439 -U fixture_test checker_test
export CHECKER_TEST_PG_URL=postgresql+asyncpg://fixture_test@127.0.0.1:55439/checker_test
export CHECKER_TEST_REDIS_URL=redis://127.0.0.1:56389/0
export CHECKER_RUN_DESTRUCTIVE_TESTS=1
if [ "${CHECKER_BROWSER_ONLY:-0}" = 1 ]; then
  CHECKER_PG_URL="$CHECKER_TEST_PG_URL" python -m alembic -c checker/stack/alembic.ini upgrade head
  python -m checker.stack.admin.e2e
  exit
fi
python -m unittest discover -s checker/stack/tests -v

# Test real server downtime separately after the suite; reset only disposable DB.
"$PG_BIN/psql" -h 127.0.0.1 -p 55439 -U fixture_test -d checker_test -v ON_ERROR_STOP=1 -c "TRUNCATE outbox,ledger,tasks,batches,accounts RESTART IDENTITY CASCADE; UPDATE settings SET value=CASE key WHEN 'price' THEN 20 WHEN 'max_batch' THEN 5 WHEN 'max_running' THEN 2 ELSE 0 END WHERE key IN ('price','max_batch','max_running','paused','emergency','maintenance');"
python -m checker.stack.tests.restart_probe prepare
kill "$PG_PID"; wait "$PG_PID"; PG_PID=
kill "$REDIS_PID"; wait "$REDIS_PID"; REDIS_PID=
sleep 1
"$PG_BIN/postgres" -D "$ROOT/pg" -h 127.0.0.1 -k '' -p 55439 > "$ROOT/pg-restart.log" 2>&1 & PG_PID=$!
"$REDIS_BIN" --bind 127.0.0.1 --port 56389 --save '' --appendonly no --protected-mode yes > "$ROOT/redis-restart.log" 2>&1 & REDIS_PID=$!
for i in 1 2 3 4 5; do "$PG_BIN/pg_isready" -h 127.0.0.1 -p 55439 -U fixture_test && break; sleep 1; done
python -m checker.stack.tests.restart_probe verify
# Test-only archive of the disposable fixture database, restored into a separate temporary database.
# The cleanup trap removes both databases and archive; no production backup is created.
"$PG_BIN/pg_dump" -h 127.0.0.1 -p 55439 -U fixture_test -Fc -f "$ROOT/fixture.dump" checker_test
"$PG_BIN/createdb" -h 127.0.0.1 -p 55439 -U fixture_test checker_restore_test
"$PG_BIN/pg_restore" -h 127.0.0.1 -p 55439 -U fixture_test --exit-on-error -d checker_restore_test "$ROOT/fixture.dump"
restored=$("$PG_BIN/psql" -h 127.0.0.1 -p 55439 -U fixture_test -d checker_restore_test -At -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM accounts a WHERE a.id='test-restartprobe' AND a.available=0 AND a.held=0 AND a.available=(SELECT sum(available_delta) FROM ledger WHERE account_id=a.id) AND a.held=(SELECT sum(held_delta) FROM ledger WHERE account_id=a.id) AND EXISTS(SELECT 1 FROM batches b JOIN tasks t ON t.batch_id=b.id WHERE b.account_id=a.id AND t.result='OK');")
test "$restored" = 1
echo 'BACKUP_RESTORE_OK fixture ledger, balance, task verified in separate disposable database'
if [ "${CHECKER_RUN_BROWSER:-0}" = 1 ]; then
  python -m checker.stack.admin.e2e
fi
