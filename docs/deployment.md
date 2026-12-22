# Deployment to an always-on VPS

This app has **no API authentication**, so the deployment pattern below keeps the PT API bound to `127.0.0.1` only and exposes Open WebUI publicly through Caddy with automatic HTTPS (Let's Encrypt). Open WebUI's built-in sign-in is the login wall. Nothing training-related is reachable from the open internet except Open WebUI itself.

## Final architecture on the droplet

```
phone (anywhere)
   │ HTTPS 443
   ▼
Caddy (reverse proxy, auto TLS)  personaltrainer.bwinsights.co.uk / pt.bwinsights.co.uk
   │ HTTP 127.0.0.1:8080
   ▼
Open WebUI (Docker or native) ──► PT API (127.0.0.1:8000, systemd)
                                     │ Google Drive
                                     └ OpenRouter LLM
```

- PT API (`:8000`) → bound to `127.0.0.1` only, never public
- Open WebUI → port 3000/8080 on the host, reached publicly only via Caddy (443)
- Caddy → terminates TLS, auto-renews certs, proxies to Open WebUI
- Open WebUI built-in auth → first signup becomes admin; that's your login wall

If you run Open WebUI in `--network host` mode it listens on 8080 directly on the host. If you run it with a Docker port mapping (`-p 0.0.0.0:3000:8080`), the PT API must be reachable from the container via `host.docker.internal:8000` (add `--add-host host.docker.internal:host-gateway`).

---

## 1. Droplet prep (one time, as root)

```bash
# Packages
apt-get update && apt-get install -y git python3 python3-venv python3-pip curl ca-certificates

# Swap (512MB droplets are tight; prevents OOM kills during builds)
fallocate -l 2G /swapfile
chmod 600 /swapfile
mkswap /swapfile
swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

# Docker
curl -fsSL https://get.docker.com | sh

# cloudflared only if you use Cloudflare Tunnel (optional; Caddy is the TLS front here)
```

Create a deploy user and the app directory:

```bash
useradd -m -s /bin/bash deploy
usermod -aG docker deploy
mkdir -p /home/deploy/personal-trainer
chown -R deploy:deploy /home/deploy/personal-trainer
```

## 2. App deployment (as the deploy user)

```bash
# On the droplet, as deploy (newgrp docker or log in again after usermod)
cd /home/deploy/personal-trainer

# venv for the PT API
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e '.[dev,drive]'

# venv for Open WebUI if running natively
python3 -m venv ~/open-webui-venv
~/open-webui-venv/bin/pip install open-webui
```

Copy your secrets from your local machine (these are **not** synced by rsync):

```bash
# From your local machine (WSL) inside personal-trainer/
scp -i ~/.ssh/personal-trainer-deploy .env deploy@<droplet-ip>:/home/deploy/personal-trainer/.env
scp -r -i ~/.ssh/personal-trainer-deploy secrets deploy@<droplet-ip>:/home/deploy/personal-trainer/secrets
```

`.env` must contain:
```
OPENROUTER_API_KEY=sk-or-...
GDRIVE_ROOT_FOLDER_ID=...
```

## 3. PT API systemd service

```bash
sudo tee /etc/systemd/system/personal-trainer.service > /dev/null <<'EOF'
[Unit]
Description=Personal Trainer API
After=network.target

[Service]
Type=simple
User=deploy
WorkingDirectory=/home/deploy/personal-trainer
Environment=PT_HOST=127.0.0.1
EnvironmentFile=/home/deploy/personal-trainer/.env
ExecStart=/home/deploy/personal-trainer/.venv/bin/python main.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now personal-trainer
```

Verify:
```bash
curl -s http://127.0.0.1:8000/health     # {"status":"ok",...}
curl -s http://127.0.0.1:8000/v1/models   # lists personal-trainer
```

## 4. Open WebUI

Pick one:

**Option A — Docker on the host (host network, reaches localhost:8000):**
```bash
docker rm -f open-webui
docker run -d --name open-webui --network host ghcr.io/open-webui/open-webui:main
docker update --restart=unless-stopped open-webui
```
With `--network host`, Open WebUI listens on the host's port 8080 and can reach the PT API at `127.0.0.1:8000`.

**Option B — Docker with port mapping (bridge):**
```bash
docker rm -f open-webui
docker run -d --name open-webui \
  --add-host host.docker.internal:host-gateway \
  -p 0.0.0.0:3000:8080 \
  ghcr.io/open-webui/open-webui:main
docker update --restart=unless-stopped open-webui
```
In this mode connect the PT API from Open WebUI via `http://host.docker.internal:8000/v1`.

**Option C — native (pip):**
```bash
~/open-webui-venv/bin/open-webui serve --host 127.0.0.1 --port 3000 &
```

Verify locally: `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8080` (or `:3000`).

## 5. Caddy reverse proxy (HTTPS, no port in URL)

**Install Caddy:**
```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install -y caddy
```

**Create `/etc/caddy/Caddyfile`** (add one block per subdomain, all proxying to Open WebUI on the host loopback):
```bash
sudo tee /etc/caddy/Caddyfile > /dev/null <<'EOF'
personaltrainer.bwinsights.co.uk {
    reverse_proxy 127.0.0.1:8080
}

pt.bwinsights.co.uk {
    reverse_proxy 127.0.0.1:8080
}
EOF
```

Validate and reload:
```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
sudo systemctl enable caddy
```

**DNS** (at names.co.uk or wherever the zone is hosted): create **A records** for `personaltrainer` and `pt` → `159.65.85.33`.

**Firewall** — open 80/443 for ACME + HTTPS and 22 for SSH/deployment. UFW alone isn't enough: the DigitalOcean cloud firewall must also allow TCP 22 (from GitHub Actions or your admin IP) or CI SSH will silently time out. The PT API on 8000 must stay denied.
```bash
sudo ufw allow 22/tcp      # SSH / GitHub Actions deploy
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 3000/tcp   # only if you use Option B port 3000 instead of host 8080
sudo ufw reload
```

Caddy fetches Let's Encrypt certs automatically (HTTP-01 needs port 80 reachable). If issuance fails, port 80 is blocked (DO cloud firewall or UFW) — confirm `curl -I http://personaltrainer.bwinsights.co.uk` works externally.

## 6. Open WebUI connection to the PT API

Open `https://personaltrainer.bwinsights.co.uk`, sign up (first account = admin), then:

- **Admin Panel → Settings → Connections**
- Add **OpenAI-compatible** connection (Chat Completions, not Responses)
- URL: `http://127.0.0.1:8000/v1` (host-network Open WebUI) **or** `http://host.docker.internal:8000/v1` (bridge mode + `--add-host host.docker.internal:host-gateway`)
- Model: `personal-trainer`

Save, refresh the model list, then chat ("give me a workout").

**Lock down signups** so only your account exists: Admin Panel → Settings → Authentication/Authentication → disable new signups (`ENABLE_SIGNUP=false`).

**Confirm the PT API is private** (should time out from outside):
```bash
curl http://<droplet-public-ip>:8000/health
```
If that responds, the API is exposed — re-check `PT_HOST=127.0.0.1` and the firewall.

## 7. GitHub Actions CI/CD (auto-deploy on push to main)

In the repo → **Settings → Secrets and variables → Actions**, add:

| Secret | Value |
|---|---|
| `DROPLET_HOST` | droplet IP |
| `DROPLET_USER` | `deploy` |
| `SSH_PRIVATE_KEY` | contents of `~/.ssh/personal-trainer-deploy` (private key) |

Generate the deploy key on your local machine and install it for the `deploy` user:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/personal-trainer-deploy -N ""
cat ~/.ssh/personal-trainer-deploy.pub   # paste into droplet as deploy via authorized_keys
```

Create `.github/workflows/deploy.yml`:

```yaml
name: Deploy to droplet
on:
  push:
    branches: [main]
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python -m pip install -e '.[dev,drive]'
      - name: Deploy
        env:
          DROPLET_HOST: ${{ secrets.DROPLET_HOST }}
          DROPLET_USER: ${{ secrets.DROPLET_USER }}
          SSH_PRIVATE_KEY: ${{ secrets.SSH_PRIVATE_KEY }}
        run: |
          eval "$(ssh-agent -s)"
          echo "$SSH_PRIVATE_KEY" | tr -d '\r' | ssh-add -
          mkdir -p ~/.ssh
          ssh-keyscan -H "$DROPLET_HOST" >> ~/.ssh/known_hosts
          rsync -avz --delete \
            -e "ssh -o StrictHostKeyChecking=accept-new" \
            --exclude='.venv/' --exclude='open-webui-venv/' --exclude='secrets/' \
            --exclude='.env' --exclude='.env.*' \
            --exclude='data/' --exclude='logs/' --exclude='pt.log' \
            --exclude='.git/' --exclude='__pycache__/' --exclude='.pytest_cache/' \
            ./ "$DROPLET_USER@$DROPLET_HOST:/home/deploy/personal-trainer/"
          ssh "$DROPLET_USER@$DROPLET_HOST" <<'REMOTE'
            set -e
            cd /home/deploy/personal-trainer
            [ -d .venv ] || python3 -m venv .venv
            .venv/bin/python -m pip install -q -e '.[dev,drive]'
            [ -f secrets/gdrive_token.json ] || echo "WARNING: secrets missing"
            sudo systemctl restart personal-trainer
            for i in $(seq 1 10); do
              curl -sf http://127.0.0.1:8000/health >/dev/null && { echo "PT API healthy"; exit 0; }
              sleep 2
            done
            echo "PT API unhealthy" >&2; exit 1
          REMOTE
```

Note: the workflow only restarts the PT API and syncs code. The `deploy` user needs passwordless sudo for the restart step. On the droplet, as root, add a narrow rule (for example):
```bash
echo 'deploy ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart personal-trainer' | sudo tee /etc/sudoers.d/deploy-pt
sudo chmod 0440 /etc/sudoers.d/deploy-pt
sudo visudo -cf /etc/sudoers.d/deploy-pt
```
Otherwise the restart step fails with a clear error. The workflow excludes `.env`/`.env.*` from rsync, backs the remote `.env` up to `/tmp/personal-trainer-env-backup` before the rsync, and restores it if the rsync removes it, so a deploy cannot delete the secret. If a deploy fails with a missing `.env`, check that you reran the latest commit (older runs before the exclusion can delete it), restore `.env`, and rerun. The deploy step retries the restart up to 3 times and then waits up to 30s for `/health` before failing. If you change Open WebUI config, do it manually (or extend the remote block to restart it).

## 8. Verify the full stack

```bash
# On the droplet
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/v1/models | head -c 200
docker ps --format "{{.Names}}\t{{.Status}}"
curl -s -o /dev/null -w "%{http_code}\n" https://personaltrainer.bwinsights.co.uk   # expect 200
```

From your phone (on the domain):
```
https://personaltrainer.bwinsights.co.uk
https://pt.bwinsights.co.uk
```

Log in, pick `personal-trainer`, and ask "give me a workout".

---

## Security recap

- `:8000` PT API → `127.0.0.1` only, never public
- `:8080`/`:3000` Open WebUI → only reachable via Caddy on 443 (or localhost if using a proxy elsewhere)
- Caddy terminates TLS with auto-renewing Let's Encrypt certs
- Open WebUI sign-in is the login wall; disable new signups to keep it to your account
- Deploy key in GitHub Secrets can only SSH as `deploy`
- `.env` and `secrets/` are copied manually once and excluded from rsync
- DigitalOcean cloud firewall + UFW allow 80/443 and 22 (key-only SSH for deploys), and deny 8000 — verify `:8000` is not reachable externally. If 22 is closed, GitHub Actions deploy times out; open it in both layers or use the DO web console to run `sudo ufw allow OpenSSH`.
