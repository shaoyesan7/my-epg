#!/bin/sh
# native_update_setup.sh - apply the 2026-12-05 rule on the box:
#   "What Threadfin can do internally gets NO external add-on;
#    only what Threadfin lacks may be added externally."
#
# Actions:
#  1) Stop Threadfin, set its INTERNAL update schedule ("update" in
#     settings.json) to 07:00 / 19:00, start Threadfin again.
#     (Threadfin's own maintenance loop then refreshes playlists and
#      XMLTV in-process at those times - no restart, no outage.)
#  2) Remove from root's crontab:
#       - the guard_epg.sh line (external EPG watcher - redundant now)
#       - the 07:00/19:00 "docker restart threadfin" lines (same job)
#     The guard_catchup line is KEPT: catch-up does not exist inside
#     Threadfin at all, so the external patch stays by the same rule.
#  3) Print before/after evidence for the record.
# Backups: settings.json.bak-native, /etc/crontabs/root.bak-native.

CONF=/mnt/sda4/threadfin/conf
CRON=/etc/crontabs/root

echo "== settings: current update schedule =="
grep -o '"update":[^]]*]' $CONF/settings.json || echo "(no update key found)"

echo "== crontab BEFORE (threadfin/guard lines) =="
grep -E 'threadfin|guard' $CRON || echo "(none)"

docker stop threadfin >/dev/null 2>&1
cp $CONF/settings.json $CONF/settings.json.bak-native
docker run --rm -v $CONF:/conf python:3-alpine python3 -c "
import json
p = '/conf/settings.json'
d = json.load(open(p))
d['update'] = ['0700', '1900']
json.dump(d, open(p, 'w'), ensure_ascii=False, indent=2)
print('update set to', d['update'])
"
docker start threadfin >/dev/null 2>&1
echo "threadfin started"

cp $CRON $CRON.bak-native
grep -v 'guard_epg' $CRON | grep -v 'docker restart threadfin' > /tmp/cron.new
cat /tmp/cron.new > $CRON
/etc/init.d/cron restart >/dev/null 2>&1

echo "== crontab AFTER (threadfin/guard lines) =="
grep -E 'threadfin|guard' $CRON || echo "(none)"

echo "== settings: new update schedule =="
grep -o '"update":[^]]*]' $CONF/settings.json || echo "(no update key found)"

echo "== containers =="
docker ps --format '{{.Names}} {{.Status}}'
echo "== native_update_setup done =="
