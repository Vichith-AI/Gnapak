# Gnapak on Lightsail, step by step

Sets Gnapak up beside an existing app on one Ubuntu Lightsail server, reached only through your
Cloudflare Tunnel at `gnapak.vichith.in`. Database, sign-in and files: PostgreSQL on the server,
Gnapak's own accounts, and AWS S3.

**Tested:** fresh migrations, limited runtime credentials, account login, API/MCP/separate worker,
production console with local single-domain routing, interruption recovery and backup/restore.
See [LOCAL_DEPLOYMENT_VALIDATION.md](LOCAL_DEPLOYMENT_VALIDATION.md). **Not tested:** this sequence on a real
Lightsail server. Stop at the first step that behaves differently and check before going on.

Each block runs on the server over SSH unless it says otherwise.

## 1. Snapshot first

Lightsail console → your instance → **Snapshots** → **Create snapshot**. This server runs
vichith.in; the snapshot is your way back.

## 2. Look before you install

```bash
lsb_release -d
python3 --version                 # needs 3.12 or newer (Ubuntu 24.04)
which node && node -v             # needs 20 or newer, ideally at /usr/bin/node
free -h && df -h /
sudo ss -ltnp
```

- Ports **3001, 8000 and 8001 must be free**. If vichith.in already uses one, change the port in the
  service file and in the tunnel route.
- Note whether PostgreSQL (5432) or Redis (6379) already run. If they do, do not change their
  passwords or restart them without checking what depends on them.
- With Python older than 3.12, stop here and use a new Ubuntu 24.04 instance instead of upgrading a
  live server.

## 3. Harden the server

**Updates**

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades
```

**Swap**, only if `free -h` shows none:

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

**Firewall** (Lightsail console → instance → **Networking**). The tunnel connects outwards, so
nothing needs to come in except SSH:

- SSH (22): **Restrict to IP address** → your IP. Tick **Allow Lightsail browser SSH** so you keep a
  way in if your IP changes.
- Delete the HTTP (80) and HTTPS (443) rules. Check the IPv6 firewall too.
- Then load https://vichith.in. If it stops working, it was not going through the tunnel: put the
  rules back.

**SSH keys only.** Keep your current session open while you check:

```bash
sudo sshd -T | grep -E '^(passwordauthentication|permitrootlogin)'
```

You want `passwordauthentication no` and `permitrootlogin` set to `no` or `without-password`.

## 4. Install packages

```bash
sudo apt install -y postgresql redis-server python3-venv python3-dev build-essential git openssl
PGV=$(ls /usr/lib/postgresql | sort -n | tail -1)
sudo apt install -y postgresql-$PGV-pgvector
sudo ss -ltnp | grep -E ':(5432|6379)'
```

Both must show `127.0.0.1` (or `[::1]`), never `0.0.0.0`.

Node, if step 2 showed none or an old one: install Node 22 from NodeSource or your usual method. If
your existing app uses a Node from `nvm`, leave it alone.

## 5. Get the code

The code is owned by your login user. The services run as a separate user that can read it but not
change it.

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin gnapak
sudo mkdir -p /opt/gnapak && sudo chown $USER:$USER /opt/gnapak
git clone https://github.com/Vichith-AI/Gnapak.git /opt/gnapak
cd /opt/gnapak
```

## 6. Create the database

This generates both passwords and writes them straight into two root-only files, so you never copy
one by hand. Run it in one SSH session.

```bash
cd /opt/gnapak
APP_PW=$(openssl rand -hex 24)
ADMIN_PW=$(openssl rand -hex 24)

sudo -u postgres psql -v ON_ERROR_STOP=1 -q <<SQL
CREATE ROLE gnapak_admin LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD '$ADMIN_PW';
CREATE ROLE gnapak_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '$APP_PW';
CREATE DATABASE gnapak OWNER gnapak_admin;
REVOKE CONNECT, TEMPORARY ON DATABASE gnapak FROM PUBLIC;
GRANT CONNECT ON DATABASE gnapak TO gnapak_app;
\c gnapak
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
GRANT USAGE ON SCHEMA public TO gnapak_app;
ALTER DEFAULT PRIVILEGES FOR ROLE gnapak_admin IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO gnapak_app;
ALTER DEFAULT PRIVILEGES FOR ROLE gnapak_admin IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO gnapak_app;
SQL

sudo install -m 600 infrastructure/deploy/gnapak.env.example /etc/gnapak.env
sudo sed -i "s/APP_PASSWORD/$APP_PW/" /etc/gnapak.env
sudo sed -i "s/^JWT_SECRET_KEY=.*/JWT_SECRET_KEY=$(openssl rand -hex 32)/" /etc/gnapak.env
sudo sed -i "s/^API_KEY_HMAC_SECRET=.*/API_KEY_HMAC_SECRET=$(openssl rand -hex 32)/" /etc/gnapak.env
sudo install -m 600 /dev/null /etc/gnapak-admin.env
echo "ALEMBIC_DATABASE_URL=postgresql+asyncpg://gnapak_admin:$ADMIN_PW@127.0.0.1:5432/gnapak" | sudo tee /etc/gnapak-admin.env > /dev/null
unset APP_PW ADMIN_PW
```

The running services get only the limited `gnapak_app` role. The owner password is used for
migrations alone.

## 7. File storage and the embedding key

**In the AWS console**

1. S3 → **Create bucket** (for example `vichith-gnapak-files`), region `ap-south-1`. Keep **Block all
   public access** on, turn **Versioning** on, leave default encryption on.
2. IAM → **Users** → create `gnapak-app`, no console access, with only this policy:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
    "Resource": "arn:aws:s3:::vichith-gnapak-files/*"
  }]
}
```

3. Create an access key for that user.

**Embeddings:** create an API key with your provider (OpenAI by default), used only for Gnapak, with
a monthly spending limit. Everyone's uploads are billed to it, and their text is sent to that
provider.

**On the server**, fill in `S3_BUCKET_NAME`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and
`LLM_API_KEY`:

```bash
sudoedit /etc/gnapak.env
```

Choose the embedding model now. Changing it later means uploading everything again.

## 8. Build

```bash
cd /opt/gnapak
python3 -m venv .venv
.venv/bin/pip install -e .
cd apps/web
npm ci
NEXT_PUBLIC_API_URL= NEXT_PUBLIC_MCP_URL=https://gnapak.vichith.in/mcp npm run build
cd /opt/gnapak
```

The empty `NEXT_PUBLIC_API_URL=` is deliberate: the web console then calls its own domain.

## 9. Create the tables

```bash
sudo bash -c 'set -a; . /etc/gnapak.env; . /etc/gnapak-admin.env; .venv/bin/alembic upgrade head'
```

## 10. Start the services

```bash
which node      # if this is not /usr/bin/node, edit ExecStart in infrastructure/deploy/gnapak-web.service
sudo cp infrastructure/deploy/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gnapak-api gnapak-mcp gnapak-worker gnapak-web
systemctl --no-pager status 'gnapak-*'
curl -fsS http://127.0.0.1:8000/health
curl -sI http://127.0.0.1:3001 | head -1
```

If a service is not `active (running)`: `journalctl -u gnapak-api -n 50 --no-pager`.

## 11. Route the tunnel

Cloudflare → Zero Trust → Networks → Tunnels → `vichith-tunnel` → Routes. Routes match from top to
bottom, so put the three path routes **above** your existing `gnapak.vichith.in` route:

| Hostname | Path | Service |
|---|---|---|
| gnapak.vichith.in | `^/v1(/.*)?$` | `http://127.0.0.1:8000` |
| gnapak.vichith.in | `^/health$` | `http://127.0.0.1:8000` |
| gnapak.vichith.in | `^/(mcp\|\.well-known)(/.*)?$` | `http://127.0.0.1:8001` |
| gnapak.vichith.in | (empty, already there) | `http://127.0.0.1:3001` |

This assumes `vichith-tunnel` runs on this server.

## 12. Create your account

Public sign-up is off. Make accounts from the server:

```bash
cd /opt/gnapak
sudo bash -c 'set -a; . /etc/gnapak.env; .venv/bin/python -m infrastructure.scripts.create_account you@example.com "Your Name"'
```

It prints a temporary password once. Sign in and change it under **Account**. Then open **Connect
agents**, create a key for one project with `read,write,mcp` (not `admin`), and run the command shown.

## 13. Harden at Cloudflare

- SSL/TLS → Edge Certificates → **Always Use HTTPS** on.
- Security → WAF → **Rate limiting rule**: path starts with `/v1/auth/`, for example 10 requests per
  10 seconds per IP, then block.
- Optional, if only you and your team use the web console: a Zero Trust **Access** application for
  `gnapak.vichith.in` as a second lock on the browser, plus a second application for path `/mcp` with
  a **Bypass** policy so agents can still connect. REST and SDK clients on `/v1` would then need an
  Access service token.

## 14. Back up

The database **is** the memory. Use a second bucket (for example `vichith-gnapak-backups`) and a
second IAM user allowed only `s3:PutObject` on it, so a compromised app cannot erase backups.

```bash
sudo snap install aws-cli --classic
sudo -H aws configure --profile gnapak-backup
sudo tee /etc/cron.daily/gnapak-backup > /dev/null <<'EOF'
#!/bin/bash
set -euo pipefail
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
sudo -u postgres pg_dump -Fc gnapak > "$tmp"
/snap/bin/aws s3 cp "$tmp" "s3://vichith-gnapak-backups/gnapak-$(date +%F).dump" --profile gnapak-backup
EOF
sudo chmod 700 /etc/cron.daily/gnapak-backup
sudo -H /etc/cron.daily/gnapak-backup
```

Set a lifecycle rule on that bucket to delete old dumps. Restore one into a scratch database once
(`pg_restore -d scratch file.dump`); an untested backup is a guess. Keep a copy of `/etc/gnapak.env`
in your password manager: without `API_KEY_HMAC_SECRET`, every agent key stops working.

## 15. Check it

From your own computer:

```bash
curl -s https://gnapak.vichith.in/health
curl -sI https://gnapak.vichith.in | grep -iE 'x-frame|strict-transport|content-security'
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://gnapak.vichith.in/mcp                 # 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://gnapak.vichith.in/v1/auth/register -H 'Content-Type: application/json' -d '{"email":"x@example.com","password":"long-enough-123","full_name":"x"}'   # 403
```

Then ask your agent to record a memory and find it again, and upload one document and check it
reaches `indexed`.

## Updating

```bash
cd /opt/gnapak
sudo -H /etc/cron.daily/gnapak-backup
git pull
.venv/bin/pip install -e .
(cd apps/web && npm ci && NEXT_PUBLIC_API_URL= NEXT_PUBLIC_MCP_URL=https://gnapak.vichith.in/mcp npm run build)
sudo bash -c 'set -a; . /etc/gnapak.env; . /etc/gnapak-admin.env; .venv/bin/alembic upgrade head'
sudo systemctl restart 'gnapak-*'
```

## If something leaks

- **An agent key:** revoke it under Connect agents.
- **A password:** change it under Account; other sessions are signed out.
- **The server or `/etc/gnapak.env`:** new `JWT_SECRET_KEY` and `API_KEY_HMAC_SECRET` (all sessions
  and agent keys stop working), new database passwords, new AWS and embedding keys.

## What this does not protect against

- No two-factor sign-in, email verification or password reset.
- No per-account usage limits, so do not open sign-up to strangers yet.
- The web console keeps its session token in browser storage.
- Row-level security stops a forgotten filter, not a compromised server or SQL injection.
