#!/usr/bin/env bash
# Switch application images only. Never replace a production database or its files.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
exec 8>/run/plan-phase1.lock
flock -n 8
old=$(readlink -f /opt/apps/plan)
[[ -L /opt/apps/plan && $old == /opt/apps/plan-releases/* && -f $old/PREVIOUS ]]
[[ $# == 1 && $1 =~ ^[0-9a-f]{40}$ && $1 == "$(cat "$old/VERSION")" ]] || {
    echo 'Provide the full revision currently selected for rollback.' >&2
    exit 1
}
previous=$(readlink -e "$(cat "$old/PREVIOUS")")
[[ $previous == /opt/apps/plan-releases/* && $previous != "$old" ]]
[[ -f $previous/.env && -f $previous/release-images.yaml && -f $previous/VERSION ]]
cd "$old"
source deploy/release-services.sh
idle
dc config --quiet
cd "$previous"
dc config --quiet
# Refuse to replace services if a previous application image is unavailable.
images=$(dc config --images backend frontend queue-worker)
test -n "$images"
for image in $images; do
    docker image inspect "$image" >/dev/null
done
cd "$old"
bash deploy/plan-maintain.sh release-backup
idle
guard_cutover
dc stop queue-worker backend
idle
cd "$previous"
start_services
verify_services
ln -s "$previous" "$old/previous.next.$$"
mv -Tf "$old/previous.next.$$" /opt/apps/plan
confirm_cutover
echo "ROLLED BACK $(cat VERSION)"
