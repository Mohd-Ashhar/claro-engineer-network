# Deployment

One ARM64 server on AWS runs Caddy, the web app, the API and the worker with Docker Compose. The database and sign-in are on Supabase.

```
deploy/aws/claro.yaml          the server, its network, image storage, logs and alarms (CloudFormation)
deploy/aws/release.sh          builds a version, uploads it and starts it on the server
deploy/aws/update.sh           runs on the server and loads the released version
deploy/docker-compose.prod.yml what runs on the server
deploy/Caddyfile               HTTPS and routing
backend/scripts/prod_env.py    prepares the settings and stores them encrypted in AWS
```

## Cost

Mumbai prices of December 2026, for a server that always runs:

| Item | US dollars a month |
|---|---|
| Server `t4g.small` | 8.18 |
| Disk, 20 GB | 1.82 |
| Public IPv4 address | 3.65 |
| Images, about 1 GB | 0.10 |
| Logs, 3 metrics and 3 alarms | 0 to 2, depending on what is left of the free allowance |
| **Total** | **about 14 to 16** |

Parameter Store, the network and Session Manager are free in this form. Research is billed by Anthropic and Tavily.

## First deployment

You need Docker, Node.js, the AWS CLI and [uv](https://docs.astral.sh/uv/). Run the commands in the main folder of the project.

If your computer knows several AWS accounts, choose the right one first: `export AWS_PROFILE=name`. Renew an expired sign-in with `aws login --profile name`.

**1. Supabase.** Create a new project in the region **South Asia (Mumbai)**. Use a password of letters and digits for the database. Then:

- Authentication > Sign In / Providers: switch off **Allow new users to sign up**. Leave email switched on.
- Database > Settings: switch on **Enforce SSL**.
- Project Settings > Data API: switch it off. The app does not use it.

**2. Server.**

```bash
aws cloudformation create-stack --region ap-south-1 --stack-name claro \
  --template-body file://deploy/aws/claro.yaml --capabilities CAPABILITY_IAM
aws cloudformation wait stack-create-complete --region ap-south-1 --stack-name claro
aws cloudformation describe-stacks --region ap-south-1 --stack-name claro --query 'Stacks[0].Outputs'
```

Add `--parameters ParameterKey=AlarmEmail,ParameterValue=you@example.com` to receive alarms by email.

**3. Address.** Create a DNS record of type A for the host name with `PublicAddress` as its value. In Cloudflare, set it to **DNS only** (grey cloud). Behind Cloudflare's proxy, all visitors would share a few addresses and hit the request limits together. Without a domain, use `https://1-2-3-4.sslip.io` with the numbers of your address. Many people share that service, so its certificate can fail for some days. A name of your own is the safer choice.

**4. Settings.** The first command writes `.env.production` and names the lines to fill in. Fill them in and run it again until it says that everything is complete.

```bash
cd backend
.venv/bin/python -m scripts.prod_env
```

**5. Database and first user.** The password of the user is shown once.

```bash
.venv/bin/python -m scripts.migrate --remote --env-file ../.env.production
.venv/bin/python -m scripts.create_user you@example.com admin "Your Name" --env-file ../.env.production
```

**6. Store the settings on AWS and start the app.**

```bash
.venv/bin/python -m scripts.prod_env --store
cd .. && deploy/aws/release.sh
```

The server does not receive the administrator's database password or the secret key of Supabase.

## Daily work

| Task | How |
|---|---|
| New version | Commit, then `deploy/aws/release.sh`. Pages can fail for some seconds while containers change |
| Go back | `deploy/aws/release.sh VERSION`. The last five images of each kind are kept, and database changes are not undone |
| New migration | Run step 5 (`scripts.migrate`) before the release |
| Changed setting | Edit `.env.production`, run `prod_env --store`, then release again |
| Read logs | `aws logs tail /claro/containers --region ap-south-1 --follow`. The streams are `caddy`, `api`, `worker` and `web` |
| Open a shell | EC2 console > the server > Connect > Session Manager. There is no SSH |
| State of the containers | In that shell: `sudo docker ps` |

## If something does not work

| Sign | Look at |
|---|---|
| The stack fails at `Server` | The console output of the server (EC2 > Actions > Monitor and troubleshoot > Get system log), or create the stack with `--disable-rollback` and read `/var/log/cloud-init-output.log` |
| `release.sh` says that the server did not start the version | The lines above that message, then the stream `api` |
| `release.sh` says that AWS refused the command | Restart the server with the command it prints. The version is already uploaded, and the server loads it at every start. This happens in our account although the AWS policy check allows the command. The reason is not known |
| The browser warns about the certificate | The stream `caddy`. The DNS record has to point at the server first |
| `EMAXCONNSESSION` in the logs | More than 15 connections to the database. Something else uses the same database user |
| The memory alarm stays on | Update the stack with `InstanceType=t4g.medium`. The server restarts, or AWS replaces it if there is a newer system image, and then loads the released version by itself. This size is not part of the AWS Free plan |

The server restarts itself when its system no longer answers, and loads the released version at every start. AWS moves it to another machine if the hardware fails.

## Limits

- One server. A failure means some minutes without the app, and no data is lost because the server holds none.
- The Free plan of Supabase has no automatic backups. Export the database regularly or use a paid plan before real use.
- Nothing checks the public address from outside. A free external monitor on `/health` would close this gap.

## Remove everything

```bash
aws cloudformation delete-stack --region ap-south-1 --stack-name claro
aws ssm get-parameters-by-path --region ap-south-1 --path /claro --recursive --query 'Parameters[].Name' --output text \
  | xargs -n 10 aws ssm delete-parameters --region ap-south-1 --names
```

This deletes the server, the images and the logs for good. The Supabase project has to be deleted in Supabase.
