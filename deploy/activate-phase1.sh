#!/usr/bin/env bash
# Run from a verified extracted package in the host console. No remote shell required.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
bundle=$(pwd -P)
sha256sum -c SHA256SUMS
rev=$(cat VERSION)
[[ "$rev" =~ ^[0-9a-f]{40}$ ]]
exec 8>/run/plan-phase1.lock
flock -n 8
old=$(readlink -f /opt/apps/plan)
[[ -L /opt/apps/plan && $old == /opt/apps/plan-releases/* && -f $old/.env && -f $old/release-images.yaml ]]
new=/opt/apps/plan-releases/phase1-$rev
if [[ -f $old/VERSION && $(cat "$old/VERSION") == "$rev" ]]; then
    echo "Already selected $rev. Verify health before retrying."
    exit 1
fi
command -v curl >/dev/null
systemctl is-active --quiet cron
test "$(df -Pm /opt/apps | awk 'NR==2{print $4}')" -gt 3072
# Check the queue once before extracting or loading images.
test "$(docker exec -i plan-admission-db-1 psql -XAt -v ON_ERROR_STOP=1 -U plan -d plan -c "SELECT count(*) FROM plan_business.task_queue WHERE status IN ('pending','running')")" = 0 || { echo 'Drain queue first'; exit 1; }
test "$(docker exec plan-backend-1 printenv PLAN_DATABASE)" = postgres
test "$(docker inspect -f '{{.State.Health.Status}}' plan-backend-1)" = healthy
# Retain failed attempts for diagnosis without blocking a verified retry.
if [[ -e $new ]]; then
    new=$(mktemp -d "$new.retry.XXXXXXXX")
else
    mkdir "$new"
fi
cd "$new"
tar -xzf "$bundle/source.tar.gz"
source deploy/release-services.sh
cp -L "$old/.env" .env
chmod 600 .env
cp "$bundle/release-images.yaml" .
sed -i '/^PLAN_WORKER_IMAGE=/d' .env
printf '\nPLAN_WORKER_IMAGE=plan-phase1-backend:%s\n' "$rev" >> .env
dc config --quiet
docker load -i "$bundle/images.tar"
for service in backend frontend; do
    test "$(docker image inspect --format '{{.Architecture}}' plan-phase1-$service:"$rev")" = amd64
done
idle
bash deploy/plan-maintain.sh release-backup
idle
guard_cutover
dc stop queue-worker backend
idle
# Additive only. Older releases ignore additional tables.
db -1 -f - < deploy/phase1.sql
start_services
verify_services
if [[ -f "$bundle/cases.json.gz" ]]; then
    docker exec -i plan-backend-1 python -m app.acceptance_import < "$bundle/cases.json.gz"
fi
printf '%s\n' "$old" > PREVIOUS
printf '%s\n' "$rev" > VERSION
printf '%s\n' 'PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin' '*/2 * * * * root /bin/bash /opt/apps/plan/deploy/plan-maintain.sh watch' '17 3 * * * root /bin/bash /opt/apps/plan/deploy/plan-maintain.sh backup' > plan-cron
ln -s "$new" "$new/active.next"
install -m 644 plan-cron /etc/cron.d/plan-phase1
mv -Tf "$new/active.next" /opt/apps/plan
confirm_cutover
echo "ACTIVE $rev"
