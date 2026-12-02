# Deploying Outage Oracle

One EC2 instance runs two Docker containers:

```
Browser ──HTTPS──▶ Caddy (web container, ports 80/443)
                     ├─ /          → React build (static files)
                     └─ /api/*     → FastAPI (backend container, port 8000, internal only)
                                       ├─ Chroma index + MiniLM model (baked into the image)
                                       └─ Groq API (likely-causes summary)
```

Caddy gets and renews the HTTPS certificate automatically (Let's Encrypt).

**Rough cost:** t3.small + 20 GB disk + public IPv4 ≈ US$20/month. Stop the instance when you don't need it live.

---

## 1. Launch the EC2 instance

AWS Console → EC2 → **Launch instance**:

| Setting | Value |
|---|---|
| Name | `outage-oracle` |
| Region | Any (this deployment uses `us-east-2`, Ohio). The Elastic IP must be allocated in the **same region** as the instance. |
| AMI | **Ubuntu Server 24.04 LTS** (64-bit x86) |
| Instance type | **t3.small** (2 GB RAM; the backend uses ~0.5 GB) |
| Key pair | Create new → `outage-oracle` → `.pem` → download it, keep it safe |
| Storage | **20 GB gp3** (the backend image is ~2.2 GB; Docker needs room to build) |
| Security group | Create new, with 3 inbound rules: **SSH 22 from My IP**, **HTTP 80 from Anywhere**, **HTTPS 443 from Anywhere** |

Then give it a fixed IP: EC2 → **Elastic IPs** → *Allocate* → select it → *Actions → Associate* → pick the instance.
Write down this IP. Everything below calls it `YOUR_IP`.

**Set a billing alarm** (Billing → Budgets → create a US$25/month budget with an email alert).

## 2. Point the domain at the server (Wix)

Wix dashboard → **Domains** → click **⋯ (Domain Actions)** next to `outage-oracle.com` → **Manage DNS Records**:

1. **A (Host)** section: set the record for the root domain (host name empty / `outage-oracle.com`) to `YOUR_IP`.
   **Delete any other A records** for the root domain. Old Wix IPs conflict with yours.
2. **CNAME (Aliases)** section: set `www` to point to `outage-oracle.com`.

Check it (from PowerShell; it can take minutes to hours to update):
```powershell
nslookup outage-oracle.com
nslookup www.outage-oracle.com
```
Both should return `YOUR_IP` before you start step 6. Caddy can only get a certificate once DNS points at the server.

## 3. Connect and install Docker

From **PowerShell** on your machine (not Command Prompt; the prompt should start with `PS`):
```powershell
# Windows' SSH refuses keys that other users can read; lock the file down once
icacls "$HOME\Downloads\outage-oracle.pem" /inheritance:r /grant:r "$($env:USERNAME):R"

ssh -i "$HOME\Downloads\outage-oracle.pem" ubuntu@YOUR_IP
```
In Command Prompt instead, use `%USERPROFILE%` and `%USERNAME%`:
`icacls "%USERPROFILE%\Downloads\outage-oracle.pem" /inheritance:r /grant:r "%USERNAME%:R"`

On the server:
```bash
curl -fsSL https://get.docker.com | sudo sh     # official Docker install script
sudo usermod -aG docker ubuntu                  # run docker without sudo
exit                                            # log out and back in for the group to apply
```

## 4. Get the code onto the server

```bash
ssh -i ~/Downloads/outage-oracle.pem ubuntu@YOUR_IP
git clone https://github.com/hetmodi2708/outage-oracle.git
cd outage-oracle
mkdir -p data
```

The Chroma index and the structured incidents are **not in git** (`.gitignore`), so copy them from your
machine. Run this in a **new PowerShell window**, from the project folder:
```powershell
cd "$HOME\OneDrive\Desktop\outage oracle"
scp -i "$HOME\Downloads\outage-oracle.pem" -r chroma ubuntu@YOUR_IP:~/outage-oracle/
scp -i "$HOME\Downloads\outage-oracle.pem" -r data\structured ubuntu@YOUR_IP:~/outage-oracle/data/
```

## 5. Create the server's `.env`

On the server, in `~/outage-oracle`:
```bash
nano .env
```
```
GROQ_API_KEY=your-groq-key
DOMAIN=outage-oracle.com
```
Save (Ctrl+O, Enter, Ctrl+X), then make it readable only by you:
```bash
chmod 600 .env
```

## 6. Start it

```bash
docker compose up -d --build      # first build takes ~5–10 minutes (downloads PyTorch CPU)
docker compose ps                 # both services should be "Up", backend "(healthy)"
docker compose logs -f web        # watch Caddy get the certificate ("certificate obtained successfully"); Ctrl+C to stop watching
```

Open **https://outage-oracle.com** and run a search. 🎉

---

## Updating after code changes

Push your changes to GitHub, then on the server:
```bash
cd ~/outage-oracle
git pull
docker compose up -d --build
```
If you re-run `ingest/index.py` locally, `scp` the `chroma` folder again (step 4) before rebuilding.

## Troubleshooting

| Symptom | Check |
|---|---|
| Site doesn't load at all | `nslookup outage-oracle.com` returns `YOUR_IP`? Security group allows 80 and 443? |
| Browser says certificate invalid | `docker compose logs web`. Caddy retries automatically once DNS is correct. |
| "Can't reach the Outage Oracle server" | `docker compose ps`: backend healthy? `docker compose logs backend` |
| Search fails with a 500 | `docker compose logs backend`. Usually a missing/invalid `GROQ_API_KEY` in `.env`. |
| Server feels stuck | `docker stats`. The backend should use ~0.5 GB; the build needs more, so run builds one at a time. |

## Test the whole stack locally first (optional)

With Docker Desktop running, from the project root:
```powershell
$env:DOMAIN="localhost"; docker compose up -d --build
```
Open https://localhost (accept the self-signed certificate warning), then `docker compose down` when done.
