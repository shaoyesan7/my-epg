#!/bin/sh
# guard_epg.sh - EPG freshness watcher for Threadfin (new box, 2026-12-03).
#
# Cloud side (my-epg "EPG Watch" workflow) rebuilds epg.xml.gz only when
# an upstream source changed AND at least 2h passed since the last build.
# This box-side guard polls the published epg.xml.gz fingerprint every
# 5 minutes (cron) and restarts Threadfin when it changed, so the box
# re-imports the fresh EPG instead of waiting for its 07:00/19:00 slots.
#
# - First run only records a baseline, never restarts.
# - Any fetch failure is fail-open: keep the old baseline, do nothing.
# - Restarts are throttled to at most one per 30 minutes.
# - The baseline is only advanced after a successful restart, so a
#   failed restart is retried on the next run.
# - A restart never cuts a channel that is already playing (Threadfin
#   answers with a 302 redirect; traffic does not transit the box).
# - After a restart, guard_catchup.sh re-applies the catchup patch
#   on its own once the rebuild goes quiet, as it already does today.

CONF=/mnt/sda4/threadfin/conf
EPG_URL=https://raw.githubusercontent.com/shaoyesan7/my-epg/main/epg.xml.gz
FP_FILE=$CONF/.epg_watch.fp
TRY_FILE=$CONF/.epg_watch.try
LOCK=$CONF/.guard_epg.lock
LOG=$CONF/fixup.log

[ -e "$LOCK" ] && exit 0
touch "$LOCK"
trap 'rm -f "$LOCK"' EXIT

fp=""
# 1) ETag
fp=$(curl -sI --max-time 20 "$EPG_URL" | grep -i '^etag:' | sed 's/^[Ee][Tt][Aa][Gg]: *//;s/\r$//' | head -1)
[ -n "$fp" ] && fp="etag:$fp"
# 2) Last-Modified
if [ -z "$fp" ]; then
  lm=$(curl -sI --max-time 20 "$EPG_URL" | grep -i '^last-modified:' | sed 's/^[Ll]ast-[Mm]odified: *//;s/\r$//' | head -1)
  [ -n "$lm" ] && fp="lm:$lm"
fi
# 3) head-hash fallback (first 64 KiB)
if [ -z "$fp" ]; then
  h=$(curl -s --max-time 20 -r 0-65535 "$EPG_URL" | sha256sum | awk '{print $1}')
  [ -n "$h" ] && fp="sha256:$h"
fi
[ -z "$fp" ] && exit 0

if [ ! -f "$FP_FILE" ]; then
  echo "$fp" > "$FP_FILE"
  echo "$(date '+%Y-%m-%d %H:%M:%S') guard_epg: baseline recorded ($fp), no restart" >> "$LOG"
  exit 0
fi

old=$(cat "$FP_FILE" 2>/dev/null)
[ "$fp" = "$old" ] && exit 0

now=$(date +%s)
last=$(cat "$TRY_FILE" 2>/dev/null || echo 0)
[ $((now - last)) -lt 1800 ] && exit 0
echo "$now" > "$TRY_FILE"

if docker restart threadfin >/dev/null 2>&1; then
  echo "$fp" > "$FP_FILE"
  echo "$(date '+%Y-%m-%d %H:%M:%S') guard_epg: EPG changed, threadfin restarted" >> "$LOG"
else
  echo "$(date '+%Y-%m-%d %H:%M:%S') guard_epg: EPG changed but restart FAILED, will retry" >> "$LOG"
fi
