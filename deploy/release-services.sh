#!/usr/bin/env bash
# Sourced by verified launchers after locking the Plan project.
db(){ docker exec -i plan-admission-db-1 psql -X -v ON_ERROR_STOP=1 -U plan -d plan "$@"; }
idle(){ test "$(db -Atc "SELECT count(*) FROM plan_business.task_queue WHERE status IN ('pending','running')")" = 0 || { echo 'Drain queue first'; return 1; }; }
dc(){ docker compose -p plan -f compose.yaml -f compose.public-retail.yaml -f deploy/compose.server.yaml -f compose.shared.yaml -f compose.business.yaml -f release-images.yaml "$@"; }
start_services(){
    dc up -d --no-build --pull never --no-deps --wait --wait-timeout 180 backend frontend queue-worker
}
verify_services(){
    local path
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
}
restore_services(){
    local rc=$?
    trap - EXIT HUP INT TERM
    if [[ $(readlink -f /opt/apps/plan) == "$old" ]]; then
        echo "Cutover failed. Restoring the original applications." >&2
        cd "$old"
        start_services
        verify_services
        echo "RESTORED $old" >&2
    fi
    exit "$rc"
}
guard_cutover(){
    trap restore_services EXIT
    trap 'exit 1' HUP INT TERM
}
confirm_cutover(){
    trap - EXIT HUP INT TERM
}
