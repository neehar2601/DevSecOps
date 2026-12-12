#!/usr/bin/env bash
# usage: ./simulate_bruteforce.sh [seconds=540] [requests_per_second=5] [base_url]
DURATION=${1:-540}; RPS=${2:-5}; URL=${3:-http://localhost:8000}
end=$((SECONDS+DURATION))
while [ $SECONDS -lt $end ]; do
  for _ in $(seq 1 "$RPS"); do
    curl -s -o /dev/null -XPOST "$URL/auth/login" \
      -H 'content-type: application/json' \
      -d "{\"username\":\"user$((RANDOM%20))\",\"password\":\"wrong-password-$RANDOM\"}" &
  done
  sleep 1; wait
done
echo "done"
