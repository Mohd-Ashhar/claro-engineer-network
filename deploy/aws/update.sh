#!/bin/bash
# Runs on the server as root: loads the released version and starts it.
# release.sh stores this file in Parameter Store. claro-update on the server fetches and runs it, after a release
# and at every start. It sets AWS_DEFAULT_REGION, CLARO_STACK and CLARO_REGISTRY.
set -euo pipefail
umask 077
exec 9> /run/claro.lock && flock 9
here=/etc/claro
mkdir -p $here
cd $here

param() { aws ssm get-parameter --name "/$CLARO_STACK/files/$1" --query Parameter.Value --output text; }
param compose > docker-compose.yml
param caddyfile > Caddyfile
chmod 644 Caddyfile
# Only root can read this file. Values are quoted, because Compose would otherwise replace a $ in them.
aws ssm get-parameters-by-path --path "/$CLARO_STACK/env" --with-decryption --output json \
  | jq -r '.Parameters[] | (.Name | split("/") | last) + "=\u0027" + .Value + "\u0027"' > env

CLARO_VERSION=$(param version)
CLARO_SITE=$(param site)
CLARO_CADDYFILE=$(sha256sum < Caddyfile)
CLARO_REGION=$AWS_DEFAULT_REGION
CLARO_LOG_GROUP=/$CLARO_STACK/containers
CLARO_ENV_FILE=$here/env
export CLARO_VERSION CLARO_SITE CLARO_CADDYFILE CLARO_REGION CLARO_LOG_GROUP CLARO_ENV_FILE

aws ecr get-login-password | docker login --username AWS --password-stdin "$CLARO_REGISTRY" 2>/dev/null
docker compose pull --quiet
docker compose up -d --remove-orphans --wait --wait-timeout 180
docker image prune -af >/dev/null
echo "Running version $CLARO_VERSION at $CLARO_SITE"
