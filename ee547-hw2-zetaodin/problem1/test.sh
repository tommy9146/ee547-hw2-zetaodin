#!/bin/bash
set -e

PORT=${PORT:-8081}
PYTHON=${PYTHON:-python3}

($PYTHON arxiv_server.py "$PORT" >/dev/null 2>&1) &
SERVER_PID=$!

cleanup() {
  kill $SERVER_PID 2>/dev/null || true
}
trap cleanup EXIT

echo "Waiting for server startup..."
sleep 1

fail() { echo "✗ $1"; exit 1; }
pass() { echo "✓ $1"; }

curl -s "http://localhost:$PORT/papers" | $PYTHON -m json.tool >/dev/null || fail "/papers endpoint failed"
pass "/papers endpoint working"

curl -s "http://localhost:$PORT/stats" | $PYTHON -m json.tool >/dev/null || fail "/stats endpoint failed"
pass "/stats endpoint working"

curl -s "http://localhost:$PORT/search?q=example" | $PYTHON -m json.tool >/dev/null || fail "/search endpoint failed"
pass "/search endpoint working"

CODE=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:$PORT/invalid")
[ "$CODE" = "404" ] || fail "404 handling failed (got $CODE)"
pass "404 handling working"

echo "Tests complete"