#!/usr/bin/env bash
# Run from a verified extracted package in the host console. No remote shell required.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
bundle=$(pwd -P)
sha256sum -c SHA256SUMS
rev=$(cat VERSION)
[[ "$rev" =~ ^[0-9a-f]{40}$ ]]
old=$(readlink -f /opt/apps/plan)
[[ -L /opt/apps/plan && $old == /opt/apps/plan-releases/* && -f $old/.env && -f $old/release-images.yaml ]]
new=/opt/apps/plan-releases/phase1-$rev
test ! -e "$new"
exec 8>/run/plan-phase1.lock
flock -n 8
command -v curl >/dev/null
systemctl is-active --quiet cron
test "$(df -Pm /opt/apps | awk 'NR==2{print $4}')" -gt 3072
db(){ docker exec -i plan-admission-db-1 psql -X -v ON_ERROR_STOP=1 -U plan -d plan "$@"; }
idle(){ test "$(db -Atc "SELECT count(*) FROM plan_business.task_queue WHERE status IN ('pending','running')")" = 0 || { echo 'Drain queue first'; return 1; }; }
dc(){ docker compose -p plan -f compose.yaml -f compose.public-retail.yaml -f deploy/compose.server.yaml -f compose.shared.yaml -f compose.business.yaml -f release-images.yaml "$@"; }
idle
test "$(docker exec plan-backend-1 printenv PLAN_DATABASE)" = postgres
test "$(docker inspect -f '{{.State.Health.Status}}' plan-backend-1)" = healthy
mkdir "$new"
cd "$new"
tar -xzf "$bundle/source.tar.gz"
cp -L "$old/.env" .env
chmod 600 .env
cp "$bundle/release-images.yaml" .
sed -i '/^PLAN_WORKER_IMAGE=/d' .env
printf '\nPLAN_WORKER_IMAGE=plan-phase1-backend:%s\n' "$rev" >> .env
dc config --quiet
docker load -i "$bundle/images.tar"
test "$(docker image inspect --format '{{.Architecture}}' plan-phase1-backend:"$rev")" = amd64
idle
bash deploy/plan-maintain.sh release-backup
rollback(){
    trap - ERR
    echo "Release check failed. Restoring previous services."
    cd "$old"
    dc up -d --no-build --no-deps --wait --wait-timeout 180 backend frontend queue-worker
    exit 1
}
trap rollback ERR
dc stop queue-worker backend
idle
# Additive only. Older releases ignore additional tables.
db -1 -f - < deploy/phase1.sql
dc up -d --no-build --no-deps --wait --wait-timeout 180 backend frontend queue-worker
curl -fsS --max-time 10 http://127.0.0.1:8080/api/health | grep -q '"ok"'
for path in login chat admin; do
    test "$(curl --max-time 10 -sS -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/$path)" = 200
done
for path in api/operations api/chat/sessions; do
    test "$(curl --max-time 10 -sS -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/$path)" = 401
done
docker exec -i plan-backend-1 python - <<'PY'
from app.database import get_conn
from app.pg_runtime import verify_schema
from app.shared_admission import ready
with get_conn() as c:
    verify_schema(c)
    assert ready()
    assert c.execute("select count(*) from users where role='admin' and enabled=1").fetchone()[0]==1
    c.execute('select memory_revision from inquiry_demo_customers limit 1')
PY
printf '%s\n' "$old" > PREVIOUS
printf '%s\n' "$rev" > VERSION
printf '%s\n' 'PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin' '*/2 * * * * root /bin/bash /opt/apps/plan/deploy/plan-maintain.sh watch' '17 3 * * * root /bin/bash /opt/apps/plan/deploy/plan-maintain.sh backup' > plan-cron
ln -s "$new" "$new/active.next"
install -m 644 plan-cron /etc/cron.d/plan-phase1
mv -Tf "$new/active.next" /opt/apps/plan
trap - ERR
echo "ACTIVE $rev"
