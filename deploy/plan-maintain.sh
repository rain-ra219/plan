#!/usr/bin/env bash
# Production Plan only. No access to the Docker socket from application containers.
set -euo pipefail
umask 077
root=/var/backups/plan-phase1
install -d -m 700 "$root"
exec 9>/run/plan-phase1.lock
if [[ $1 != release-backup ]]; then flock -n 9 || exit 0; fi
event(){
    logger -t plan-ops -- "$1 $2"
    docker exec plan-backend-1 python -c 'import sys;from app.operations import record;record(*sys.argv[1:])' "$1" "$2" >/dev/null 2>&1 || true
}
case "$1" in
backup|release-backup)
    trap 'event database backup-failed' ERR
    test "$(df -Pm "$root" | awk 'NR==2{print $4}')" -gt 2048
    out=$(mktemp "$root/.dump.XXXXXXXX")
    trap 'rm -f -- "$out"' EXIT
    docker exec plan-admission-db-1 pg_dump -U plan -d plan -Fc > "$out"
    docker exec -i plan-admission-db-1 pg_restore -f /dev/null < "$out"
    docker exec -i plan-admission-db-1 pg_restore -l < "$out" | grep 'TABLE DATA plan_business chat_sessions ' >/dev/null
    file="$root/$1-$(date -u +%Y%m%dT%H%M%S).dump"
    mv "$out" "$file"
    sha256sum "$file" > "$file.sha256"
    sha256sum -c "$file.sha256"
    docker exec plan-backend-1 touch /app/data/verified-backup
    event database backup-verified
    # Retain release backups. Rotate only daily dumps created here after a verified replacement.
    if [[ $1 == backup ]]; then
        find "$root" -maxdepth 1 -type f -name 'backup-????????T??????.dump*' -mtime +30 -delete
    fi
    ;;
watch)
    for s in backend frontend queue-worker; do
        name="plan-$s-1"
        state=$(docker inspect -f '{{if .State.Running}}{{.State.Health.Status}}{{else}}stopped{{end}}' "$name") || { event "$s" missing; continue; }
        counter="/run/plan-check-$s"
        if [[ $state != unhealthy ]]; then
            if [[ -f $counter && $state == healthy ]]; then event "$s" recovered; rm -f "$counter"; fi
            if [[ $state == stopped ]]; then event "$s" stopped; fi
            continue
        fi
        n=$(cat "$counter" 2>/dev/null || echo 0)
        echo "$((n+1))" > "$counter"
        event "$s" unhealthy
        if ((n>=2)) && ! find "$root" -maxdepth 1 -name "restart-$s" -mmin -30 | grep -q .; then
            # Avoid restarting a worker or backend while a business job is in flight.
            if [[ $s != frontend ]]; then
                busy=$(docker exec plan-admission-db-1 psql -XAt -U plan -d plan -c "SELECT count(*) FROM plan_business.task_queue WHERE status='running'") || continue
                [[ $busy == 0 ]] || continue
            fi
            touch "$root/restart-$s"
            docker restart -t 120 "$name" >/dev/null
            event "$s" restarted
        fi
    done
    ;;
*) exit 2;;
esac
