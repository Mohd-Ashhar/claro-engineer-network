#!/bin/bash
# Put a version of the app on the server.
#
#   deploy/aws/release.sh            build the current commit and start it
#   deploy/aws/release.sh VERSION    start an earlier version again, for example after a faulty one
#
# Needs Docker, Node.js, the AWS CLI and a complete .env.production (python -m scripts.prod_env).
set -euo pipefail
cd "$(dirname "$0")/../.."
stack=${CLARO_STACK:-claro}
export AWS_REGION=ap-south-1 AWS_DEFAULT_REGION=ap-south-1 AWS_PAGER=""

stop() { echo "$1" >&2; exit 1; }
setting() { sed -n "s/^$1=//p" .env.production; }

[ -f .env.production ] || stop "There is no .env.production. Run python -m scripts.prod_env in backend first."
[ -z "$(git status --porcelain)" ] || stop "Commit your changes first, so that the version says what is in it."
version=${1:-$(git rev-parse --short=12 HEAD)}
site=$(setting CLARO_PUBLIC_BASE_URL); site=${site#https://}
[ -n "$site" ] || stop "CLARO_PUBLIC_BASE_URL is missing in .env.production."

output() {
  aws cloudformation describe-stacks --stack-name "$stack" --output text \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue"
}
server=$(output ServerId) registry=$(output Registry)
stored=$(aws ssm get-parameters-by-path --path "/$stack/env" --query 'length(Parameters)' --output text)
[ "$stored" -ge 7 ] || stop "The server has no settings yet. Run python -m scripts.prod_env --store in backend."

pushed() { aws ecr describe-images --repository-name "$stack/$1" --image-ids imageTag="$version" >/dev/null 2>&1; }

if pushed backend && pushed frontend; then
  echo "Version $version is already built."
elif [ $# -gt 0 ]; then
  stop "Version $version is not stored any more. Check out its commit and run this without a version."
else
  work=$(mktemp -d)
  trap 'rm -rf "$work"; docker logout "$registry" >/dev/null 2>&1' EXIT

  echo "Building version $version"
  docker build -q --platform linux/arm64 -t "$registry/backend:$version" backend

  # The web app is built outside Docker, which needs far less memory there. Its files are the same on every system.
  # The addresses are compiled in. An empty CLARO_API_INTERNAL_URL overrules the one in .env.local.
  (
    cd frontend
    NEXT_PUBLIC_SUPABASE_URL=$(cd .. && setting CLARO_SUPABASE_URL) \
    NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=$(cd .. && setting CLARO_SUPABASE_PUBLISHABLE_KEY) \
    CLARO_API_INTERNAL_URL="" NEXT_TELEMETRY_DISABLED=1 npm run build
    mkdir -p "$work/srv/.next"
    cp -R .next/standalone .next/static "$work/srv/.next/"
  )
  if grep -rqE '127\.0\.0\.1:55321' "$work/srv/.next/static"; then stop "The web app still contains a local address."; fi
  docker build -q --platform linux/arm64 --build-context build="$work" -t "$registry/frontend:$version" frontend

  aws ecr get-login-password | docker login --username AWS --password-stdin "$registry" >/dev/null
  for image in backend frontend; do pushed $image || docker push -q "$registry/$image:$version"; done
fi

echo "Starting version $version on the server"
put() { aws ssm put-parameter --name "/$stack/files/$1" --type String --overwrite --value "$2" >/dev/null; }
put compose file://deploy/docker-compose.prod.yml
put caddyfile file://deploy/Caddyfile
put site "$site"
put version "$version"
put update file://deploy/aws/update.sh
command=$(aws ssm send-command --instance-ids "$server" --document-name AWS-RunShellScript \
  --parameters commands=/usr/local/bin/claro-update --query Command.CommandId --output text)
state=Pending
for _ in $(seq 1 75); do
  sleep 4
  state=$(aws ssm get-command-invocation --command-id "$command" --instance-id "$server" \
    --query Status --output text 2>/dev/null || echo Pending)
  case $state in Pending | InProgress | Delayed) ;; *) break ;; esac
done
if [ "$state" != Success ]; then
  detail=$(aws ssm get-command-invocation --command-id "$command" --instance-id "$server" \
    --query StatusDetails --output text)
  if [ "$detail" = AccessDenied ]; then
    stop "AWS refused the command to the server. Version $version is uploaded, and the server loads it when it restarts:
  aws ec2 reboot-instances --region $AWS_REGION --instance-ids $server
The site is away for about two minutes. Then check https://$site/login"
  fi
  aws ssm get-command-invocation --command-id "$command" --instance-id "$server" \
    --query '[StandardOutputContent, StandardErrorContent]' --output text | tail -40
  stop "The server did not start version $version ($state)."
fi

# The first time, this includes getting the certificate.
for path in /health /login; do
  curl -fsS -o /dev/null --retry 20 --retry-delay 3 --retry-all-errors "https://$site$path" || stop "https://$site$path does not answer."
done
echo "Version $version runs at https://$site"
