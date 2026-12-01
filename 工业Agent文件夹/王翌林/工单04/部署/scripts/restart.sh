#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common.sh"
bash 部署/scripts/stop.sh
bash 部署/scripts/start.sh
