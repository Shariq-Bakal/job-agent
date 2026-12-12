# Auto-start with systemd (instead of start.sh)

Two **user** services (no sudo needed):

| Service | What | Port |
|---|---|---|
| `job-agent-backend` | FastAPI API + scheduler | 8010 |
| `job-agent-frontend` | Next.js Dashboard | 3000 |

They start when you log in, and systemd restarts them within 10 seconds if they crash.

## Switch from start.sh (one time)

1. Stop `start.sh`: go to its terminal and press `Ctrl+C`. Check that nothing is left:
   `ss -ltn | grep -E ':(8010|3000) '` should print nothing.
2. Install and start the services:
   ```bash
   cd ~/Desktop/job-agent
   scripts/service.sh install
   ```
3. Open http://localhost:3000. Check `scripts/service.sh status` says `active (running)` twice.
4. From now on, don't run `start.sh` (both would want the same ports).

## Daily commands

```bash
scripts/service.sh status            # running?
scripts/service.sh restart           # after changing backend/.env or pulling new code
scripts/service.sh stop              # stop both (they start again at next login)
scripts/service.sh start
scripts/service.sh logs              # follow both logs (Ctrl+C to quit)
scripts/service.sh logs backend      # only the API / scheduler
journalctl --user -u job-agent-backend --since "1 hour ago"   # older logs
```

## Notes

- The backend runs **without** `--reload`: after changing Python code, run `scripts/service.sh restart`.
  The frontend runs in production mode (`npm run build` then `npm run start`): it uses far less
  memory than `npm run dev`. The build runs at every start (about a minute), so after changing
  frontend code also run `scripts/service.sh restart`.
- After a change to the files in this folder, run `scripts/service.sh install` again (it copies them).
- The installer writes the folder of your current `node` into the frontend service (systemd doesn't
  load nvm). After switching Node versions with nvm, run `scripts/service.sh install` again.
- Services start at **login**. To start them at boot even without logging in:
  `sudo loginctl enable-linger $USER` (optional).
- Go back to start.sh: `scripts/service.sh uninstall`.
