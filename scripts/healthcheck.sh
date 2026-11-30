#!/bin/sh
set -eu
origin=${1:-http://127.0.0.1:8080}
curl --fail --silent --show-error --max-time 10 "$origin/api/health"
printf '\n'
curl --fail --silent --show-error --max-time 10 "$origin/api/ready"
printf '\n'
