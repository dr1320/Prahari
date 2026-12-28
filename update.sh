#!/usr/bin/env bash
# Update Prahari on Linux or macOS: ./update.sh
#
# Gets the new release files, checks that the disk has room, runs `make upgrade`
# (which backs up, upgrades the database and waits until everything runs) and
# removes the images of earlier versions. update.cmd does the same on Windows.
#
#   ./update.sh                    update
#   MIN_FREE_GB=8 ./update.sh      accept less free disk space than 15 GB
#   ./update.sh --no-fetch         use the files that are here
#
# Exit codes: 0 updated, 1 something has to be fixed first and nothing was
# changed, 2 the upgrade did not finish.
#
# Written for the bash 3.2 that macOS ships.
set -u
cd "$(dirname "$0")" || exit 1

MIN_FREE_GB="${MIN_FREE_GB:-15}"
FETCH=1
for arg in "$@"; do
  case "$arg" in
    --no-fetch) FETCH=0 ;;
    -h | --help) sed -n '2,15s/^# \{0,1\}//p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg. See ./update.sh --help" >&2; exit 1 ;;
  esac
done
case "$MIN_FREE_GB" in '' | *[!0-9]*) echo "MIN_FREE_GB has to be a whole number." >&2; exit 1 ;; esac

step() { printf '\n==> %s\n' "$1"; }
stop() {
  printf '\nSTOPPED: %s\n' "$1" >&2
  shift
  for line in "$@"; do printf '    %s\n' "$line" >&2; done
  printf '    Nothing that was running has been changed.\n' >&2
  exit 1
}

step "Checking this computer"
[ -f docker-compose.yml ] && [ -f Makefile ] || stop "This is not the Prahari folder."
[ -f .env ] || stop "The settings file .env is missing." \
  "It holds the passwords and the key that opens your saved connections." \
  "Put it back from your copy. Do not create a new one."
for tool in docker make python3; do
  command -v "$tool" >/dev/null 2>&1 || stop "$tool is not installed." "Install it with your system's package manager."
done
if ! answer=$(docker info --format '{{.DockerRootDir}}' 2>&1); then
  case "$answer" in
    *"permission denied"*) stop "This user may not use Docker." "Run this as the user who installed Prahari, or with sudo." ;;
    *) stop "Docker is not answering." "Start it, for example with: sudo systemctl start docker" ;;
  esac
fi

# Docker's data and this folder, where the backup goes, can be on different disks.
# With Docker Desktop the first is inside a virtual machine and cannot be seen.
for place in "$answer" "$PWD"; do
  [ -d "$place" ] || continue
  free=$(df -Pk "$place" 2>/dev/null | awk 'NR == 2 { print int($4 / 1048576) }')
  [ -n "$free" ] || continue
  if [ "$free" -lt "$MIN_FREE_GB" ]; then
    stop "The disk of $place has $free GB free. An update needs about $MIN_FREE_GB GB." \
      "A full disk stops Docker, and Prahari with it." \
      "To go on anyway:  MIN_FREE_GB=$free ./update.sh"
  fi
  echo "    $free GB free for $place"
done

if [ "$FETCH" = 1 ] && [ -d .git ]; then
  step "Getting the new release files"
  command -v git >/dev/null 2>&1 || stop "git is not installed."
  before=$(git rev-parse HEAD)
  git pull --ff-only || stop "The new release files could not be fetched." \
    "Read the message from git above. If files in this folder were edited, git names them." \
    "Your settings in .env are not affected."
  if [ "$(git rev-parse HEAD)" != "$before" ]; then
    # This script may be one of the files that changed.
    export MIN_FREE_GB
    exec bash ./update.sh --no-fetch
  fi
fi

# `make up-full` starts more parts and passes two settings that are nowhere else.
# Upgrading without them would leave those parts on the old version and switch
# off the event lake.
upgrade=(make upgrade)
if docker compose --profile full ps -a --format '{{.Service}}' 2>/dev/null | grep -qx ueba; then
  echo "    The full setup is installed."
  export PRAHARI_LAKE_WRITER_ENABLED=true PRAHARI_GRAPH_ENABLED=true
  upgrade=(make upgrade PROFILE=full)
fi
"${upgrade[@]}" || {
  printf '\nSTOPPED: the upgrade did not finish. The reason is above.\n' >&2
  printf '    If a backup was made, it is the newest file in %s/backups.\n' "$PWD" >&2
  printf '    Do not delete anything. It is safe to run this again.\n' >&2
  exit 2
}

# Only images that no container uses, that no tag names any more, and that carry
# Prahari's own description. Other projects' images are not touched.
docker image prune -f --filter 'label=org.opencontainers.image.description=Prahari - Self-hosted AI Security Operations Center' >/dev/null || true
printf '\nPrahari %s is running.\n' "$(head -1 VERSION 2>/dev/null)"
