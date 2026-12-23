#!/bin/bash
# =============================================================================
# AmpHive VM Bootstrap Script
# Run once on a fresh Ubuntu VM to install Docker and Compose v2 and enable the
# daemon. The whole rebuild is in deploy/docs/oracle_server.md.
# Usage (Git Bash, from the repo root):
#   tr -d '\r' < deploy/scripts/startup.sh | ssh -i ~/.ssh/oci_amphive \
#     -o IdentitiesOnly=yes -o UserKnownHostsFile=deploy/config/prod_known_hosts \
#     -o StrictHostKeyChecking=yes -o ConnectTimeout=15 ubuntu@mqtt.amphive.app 'bash -s'
# =============================================================================

set -euo pipefail

echo "[1/3] Updating package index..."
sudo apt-get update

echo "[2/3] Installing Docker..."
sudo apt-get install -y docker.io docker-compose-v2

echo "[3/3] Enabling Docker daemon..."
sudo systemctl enable docker
sudo systemctl start docker

echo "VM bootstrap complete. Docker is running."
