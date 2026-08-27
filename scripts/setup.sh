#!/usr/bin/env bash
set -euo pipefail

ORFS_COMMIT="8359fde81991e6118b15b8a93fcde606b577794d"
ORFS_IMAGE="openroad/orfs@sha256:6b279bd4f039c2224e03a94795511a43d69fc9665f4fe33381172cf49d0ce627"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ORFS_DIR="$REPO_ROOT/external/OpenROAD-flow-scripts"
SKIP_IMAGE=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --orfs-dir) ORFS_DIR="$(realpath -m "$2")"; shift 2 ;;
    --skip-image) SKIP_IMAGE=true; shift ;;
    -h|--help)
      echo "Usage: scripts/setup.sh [--orfs-dir PATH] [--skip-image]"
      exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

for command in git python3; do
  command -v "$command" >/dev/null || { echo "Missing required command: $command" >&2; exit 2; }
done

python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "Python 3.10 or newer is required." >&2; exit 2;
}

if [[ ! -d "$ORFS_DIR/.git" ]]; then
  mkdir -p "$(dirname "$ORFS_DIR")"
  git clone --filter=blob:none --no-checkout \
    https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts.git "$ORFS_DIR"
fi
git -C "$ORFS_DIR" fetch --depth 1 origin "$ORFS_COMMIT"
git -C "$ORFS_DIR" checkout --detach "$ORFS_COMMIT"

python3 -m venv "$REPO_ROOT/.venv"
"$REPO_ROOT/.venv/bin/python" -m pip install --upgrade pip
"$REPO_ROOT/.venv/bin/python" -m pip install -e "$REPO_ROOT"

if ! $SKIP_IMAGE; then
  command -v docker >/dev/null || { echo "Docker is required unless --skip-image is used." >&2; exit 2; }
  docker info >/dev/null || { echo "Docker is installed but its service is not available." >&2; exit 2; }
  docker pull "$ORFS_IMAGE"
fi

echo
echo "FlowPilot setup complete."
echo "Activate it: source '$REPO_ROOT/.venv/bin/activate'"
echo "Check it:    flowpilot doctor --orfs '$ORFS_DIR'"
echo "Try it:      flowpilot demo --orfs '$ORFS_DIR'"
