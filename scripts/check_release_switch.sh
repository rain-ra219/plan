#!/usr/bin/env bash
# A disposable directory and simulated services. No Docker daemon, live paths or secrets.
set -euo pipefail
root=$(mktemp -d)
mkdir -p "$root"/{bin,apps/plan-releases/original,bundle/deploy,run,cron}
cd "$(dirname "$0")/.."
for script in activate-phase1 release-services rollback-phase1; do
    sed -e "s|/opt/apps|$root/apps|g" -e "s|/run/plan-phase1|$root/run/plan-phase1|g" \
        -e "s|/etc/cron.d|$root/cron|g" "deploy/$script.sh" > "$root/bundle/deploy/$script.sh"
done
cd "$root/bundle"
export PATH="$root/bin:$PATH" TEST_ROOT="$root"
old="$root/apps/plan-releases/original"
printf '%040d\n' 1 > "$old/VERSION"
touch "$old"/{.env,release-images.yaml}
ln -s "$old" "$root/apps/plan"
printf '%040d\n' 2 > VERSION
cat > "$root/bin/docker" <<'SCRIPT'
#!/usr/bin/env bash
set -eu
case "$*" in
    *"printenv PLAN_DATABASE") echo postgres ;;
    inspect*) echo healthy ;;
    *"psql "*"SELECT count"*) echo 0 ;;
    "image inspect --format"*) echo amd64 ;;
    *"config --images"*) echo fake-image ;;
    *" up -d "*) echo "$PWD" > "$TEST_ROOT/running" ;;
    *"python -"*) cat >/dev/null ;;
esac
SCRIPT
cat > "$root/bin/curl" <<'SCRIPT'
#!/usr/bin/env bash
if [[ -e $TEST_ROOT/broken && $PWD != */original ]]; then exit 22; fi
case "$*" in
    *api/health) echo '{"status":"ok"}' ;;
    *api/*) echo 401 ;;
    *) echo 200 ;;
esac
SCRIPT
printf '#!/bin/sh\necho 0\n' > "$root/bin/id"
printf '#!/bin/sh\nexit 0\n' > "$root/bin/systemctl"
printf '#!/bin/sh\necho disk; echo a b c 99999\n' > "$root/bin/df"
chmod +x "$root/bin/"*
touch images.tar release-images.yaml deploy/phase1.sql
printf 'test "$1" = release-backup\n' > deploy/plan-maintain.sh
tar -czf source.tar.gz deploy
sha256sum source.tar.gz images.tar VERSION release-images.yaml > SHA256SUMS
touch "$root/broken"
if bash deploy/activate-phase1.sh; then exit 1; fi
test "$(cat "$root/running")" = "$old"
test "$(readlink -f "$root/apps/plan")" = "$old"
mv "$root/broken" "$root/repaired"
bash deploy/activate-phase1.sh
new=$(readlink -f "$root/apps/plan")
test "$new" != "$old"
test "$(cat "$root/running")" = "$new"
if bash "$new/deploy/rollback-phase1.sh" "$(cat "$old/VERSION")"; then exit 1; fi
test "$(cat "$root/running")" = "$new"
bash "$new/deploy/rollback-phase1.sh" "$(cat VERSION)"
test "$(cat "$root/running")" = "$old"
test "$(readlink -f "$root/apps/plan")" = "$old"
echo 'PASS: failed check, automatic restore, retry, stale revision refusal, rollback'
