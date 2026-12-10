# Deploying the Rummikub leaderboard (Linux server)

The app is one FastAPI process + SQLite. Hard resource limits (core cap, memory
cap, between-turn freezing) need **cgroups v2**, which systemd delegates to the
service via `Delegate=yes` in the unit below.

## Steps

```bash
# 1. service user + repo
sudo useradd -r -m -d /opt/rummikub-leaderboard rummikub
sudo -u rummikub git clone <repo-url> /opt/rummikub-leaderboard
cd /opt/rummikub-leaderboard

# 2. environment (locked) — needs python >= 3.11 and uv
curl -LsSf https://astral.sh/uv/install.sh | sh
sudo -u rummikub ~/.local/bin/uv sync --locked --no-group dev

# 3. secrets (NOT in git): admin token for /admin routes
sudo tee /etc/rummikub-leaderboard.env <<'EOF'
ADMIN_TOKEN=<long random string>
EOF
sudo chmod 600 /etc/rummikub-leaderboard.env
sudo chown rummikub:rummikub /etc/rummikub-leaderboard.env

# 4. writable runtime dirs (data/, submissions/, repos/ are gitignored)
sudo -u rummikub mkdir -p data submissions repos
# submission git history also needs `git` on the service user's PATH, and the
# repo dir writable by that user (if you clone as root but run the service as
# another user, add: sudo -u rummikub git config --global --add safe.directory /opt/rummikub-leaderboard)
# if you have submissions from before the git-history feature was deployed,
# backfill their history once:  sudo -u rummikub uv run python tools/backfill_history.py

# 5. systemd service + nginx
sudo cp deploy/rummikub.service /etc/systemd/system/
sudo cp deploy/nginx.conf /etc/nginx/sites-available/rummikub   # edit server_name
sudo ln -sf /etc/nginx/sites-available/rummikub /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo systemctl daemon-reload && sudo systemctl enable --now rummikub

# 6. HTTPS
sudo certbot --nginx -d rummikub.example.edu
```

## Verify the hard limits are live

```bash
# cgroups v2 present and delegated to the service?
systemctl show rummikub -p Delegate,ControlGroup
ls /sys/fs/cgroup/system.slice/rummikub.service/   # should list cgroup.controllers

# smoke test
cd /opt/rummikub-leaderboard
sudo -u rummikub .venv/bin/python -m rummikub.cli demo --seed 1
curl -s http://127.0.0.1:8000/api/leaderboard
```

## Operating it

- Students: `uv run python -m rummikub.cli add-student <name>` → hand them the
  printed token; they log in at the site, upload submissions themselves.
- Run a round: **Admin page → Run next round** (or
  `python -m rummikub.cli run-round -v`). Per-turn time limit, core cap,
  runner mode, tournament format are all in `config.yaml` — edit and
  `sudo systemctl restart rummikub`.
- Logs: `sudo journalctl -u rummikub -f`
- Backups: `data/leaderboard.db` (SQLite — copy while running is fine with
  `sqlite3 data/leaderboard.db .backup data/backup.db`).

## Notes

- The service must run on **Linux with cgroups v2 unified** (`mount | grep cgroup`).
  On macOS the app works for development but core caps degrade to best-effort
  (wall-clock kill and output caps still enforced).
- Student code runs sandboxed per turn/game: wall-clock kill of the whole
  process group, output caps, cgroup cpu/memory/pids caps, frozen between turns
  in persistent mode, scratch dir under `data/scratch`.
- Uploads are smoke-tested (one probe run, `submission.smoke_test_time_limit_seconds`
  = 30 s default), and each player gets one pre-game warm-up invocation
  (`runner.warmup_time_limit_seconds` = 60 s) so one-time compiles are not
  charged to turns. Keep nginx `proxy_read_timeout` above the smoke-test limit
  if you raise it (default 60 s is fine for the defaults).
