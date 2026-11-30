#!/bin/sh
set -eu
if [ "$#" -ne 1 ]; then
  printf '%s\n' 'Cách dùng: sh scripts/monitor.sh TÊN_DỰ_ÁN' >&2
  exit 2
fi
project=$1
docker compose -p "$project" ps
ids=$(docker compose -p "$project" ps -q)
if [ -z "$ids" ]; then
  printf '%s\n' 'Không có dịch vụ đang chạy.' >&2
  exit 1
fi
# Container IDs contain no whitespace except the list separators.
# shellcheck disable=SC2086
docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}} {{.BlockIO}}' $ids
for service in web api worker db; do
  docker compose -p "$project" exec -T "$service" sh -c '
    for name in memory.current memory.peak memory.events cpu.max cpu.stat; do
      file=/sys/fs/cgroup/$name
      if [ -r "$file" ]; then printf "\n%s\n" "$name"; cat "$file"; fi
    done
  '
done
docker compose -p "$project" exec -T api df -k /data
if [ -r /proc/meminfo ]; then
  awk '/^MemTotal:|^MemAvailable:/ {print}' /proc/meminfo
fi
