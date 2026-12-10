#!/usr/bin/env bash
# Standalone so it can be copied to the old machine before git pull.
set -euo pipefail
umask 077
die() { echo "Error: $*" >&2; exit 1; }
usage() {
  echo 'Usage: bash backup_old_app.sh {cloud|edge|satos} [--repo DIR] [--old-dir DIR] [--service NAME] [--writer NAME] [--include PATH] [--output DIR] [--check|--backup]'
}
role=${1:-}
case "$role" in
  cloud) node=original_server; entry=server.py; service=wild-animal-server-main ;;
  edge) node=KD_pi_server; entry=main.py; service=wild-animal-edge-main ;;
  satos) node=satos; entry=gmail_image_saver.py; service=satos-integration-main ;;
  --help|-h) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac
shift
repo= old= mode=check output=/var/backups/wild-animals-old-app
extra=() writers=()
while (($#)); do
  case "$1" in
    --repo) repo=${2:?}; shift 2 ;;
    --old-dir) old=${2:?}; shift 2 ;;
    --service) service=${2:?}; shift 2 ;;
    --writer) writers+=("${2:?}"); shift 2 ;;
    --include) extra+=("${2:?}"); shift 2 ;;
    --output) output=${2:?}; shift 2 ;;
    --backup|--check) mode=${1#--}; shift ;;
    *) usage >&2; exit 2 ;;
  esac
done
repo=$(realpath -e -- "${repo:-$(git rev-parse --show-toplevel)}")
old=$(realpath -e -- "${old:-$repo/$node}")
[[ -f "$old/$entry" ]] || die "Old entry point not found: $old/$entry"
output=$(realpath -m -- "$output")
[[ $output != "$repo" && $output != "$repo/"* ]] || die 'Choose a backup directory outside the checkout'
paths=()
add_path() {
  local source
  source=$(realpath -e -- "$1") || die "Missing path: $1"
  [[ $source != / && $source != "$output" && $output != "$source/"* ]] || die "Source contains backup destination: $source"
  paths+=("${source#/}")
}
add_path "$old"
shopt -s nullglob
for source in "$repo"/*.py; do add_path "$source"; done
for source in "${extra[@]}"; do add_path "$source"; done
units=("$service" "${writers[@]}")
case "$role" in
  cloud|edge) units+=("wild-animal-$role-sftp-inbox") ;;
esac
[[ $role != edge ]] || units+=(wild-animal-edge-ftp)
printf 'Archive source: /%s\n' "${paths[@]}"
printf 'Destination: %s\n' "$output"
printf 'Service to check: %s\n' "${units[@]}"
[[ $mode == backup ]] || exit 0
(( EUID == 0 )) || die 'Run --backup with sudo'
for unit in "${units[@]}"; do
  [[ $unit =~ ^[a-zA-Z0-9_@.-]+$ && $unit != -* ]] || die "Invalid service: $unit"
  load=$(systemctl show "${unit%.service}.service" -p LoadState --value) || [[ $load == not-found ]] || die "Cannot inspect $unit"
  if [[ $load == not-found && $unit != "$service" ]]; then continue; fi
  [[ $load == loaded ]] || die "Check the service name: $unit ($load)"
  state=$(systemctl show "${unit%.service}.service" -p ActiveState --value)
  [[ $state == inactive || $state == failed ]] || die "Stop the writer before backup: $unit ($state)"
done
mkdir -p -- "$output"
work=$(mktemp -d -- "$output/$role-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX")
archive="$work/old-app.tar"
printf 'Writing to %s\n' "$work"
# Publish only after comparing the archive with the stopped source.
tar --acls --xattrs --numeric-owner -cf "$archive.partial" -C / -- "${paths[@]}"
tar --acls --xattrs --numeric-owner -df "$archive.partial" -C /
mv -- "$archive.partial" "$archive"
(cd -- "$work" && sha256sum old-app.tar > SHA256SUMS)
printf 'Verified backup: %s\n' "$archive"
