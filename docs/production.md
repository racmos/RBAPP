# Production go-live guide

The one ordered guide for the **owner** to turn the current server into production (D-F12-6 option A: the
dev server and its database are promoted; no new host, nothing exported or imported). Every step is done by
the owner by hand; an agent never changes the proxy, the firewall, systemd or the host
(`docs/knowledge/ops-runbook.md` → "Never"). Each step gives the exact command or the runbook section to
follow; the runbook stays the reference and is not copied here.

Placeholders (never write the real values in a tracked file, a chat or a ticket):

| Placeholder | Meaning |
|---|---|
| `<PUBLIC_HOST>` | the public host name of the site (the certificate's name) |
| `<APP_HOST>` | the address of the host that runs Gunicorn, as the Nginx host reaches it |
| `<NGINX_HOST_IP>` | the address the Nginx host uses to reach `<APP_HOST>` |
| `<CERT_DIR>` | the certificate folder on the Nginx host (certbot: `/etc/letsencrypt/live/<PUBLIC_HOST>`) |
| `<NGINX_LOG_DIR>` | the folder of this site's Nginx logs |
| `<URL>` | `https://<PUBLIC_HOST>` |
| `<deployed checkout>`, `<service environment file>`, `<service user>` | as in the runbook (`ops.local.md` has the values) |

Today (2026-12-01): Nginx with TLS runs on **another host**; the app is `rbapp.service`, Gunicorn on port
**5000** (1 worker x 4 threads, timeout 300) reading the checkout's `.env` (`RB_ENV=development`).
F12-a to F12-e are merged. The proxy template is `docs/nginx_config` (F12-f).

## 0. Prerequisites and open decisions

Prerequisites:

- The deployed checkout is at the `main` that has F12-a..f, deployed with the deploy script
  (`docs/knowledge/ops-runbook.md` → "Deploy script (F12-c)"). The production data reset is done (`state.md`,
  RESET row).
- `flask config check` with today's settings exits 0 (`docs/knowledge/ops-runbook.md` → "Configuration check
  (F12-a)").
- A fresh database backup exists (the nightly one, or `venv/bin/python scripts/backup.py run`).

Decisions still open (decide before the step that needs them):

| Decision | Needed by | Recommendation / today |
|---|---|---|
| Final host name and DNS (D-F12-1) | step 1 | Keep the `/riftbound` base path, so the manifest, the service worker scope and every route stay the same. Installs of the PWA from another origin do not move: users install again from `<URL>/riftbound/app/`. |
| Google / Discord sign-in (F9-f, F9-g) | none | **Deferred** (owner, 2026-11-30): production signs in with password + optional 2FA. No OAuth app, zone or variable to set. |
| Password recovery | step 8 | **Manual** (no e-mail delivery): `venv/bin/flask users set-password <username>`, `venv/bin/flask users reset-2fa <username>`, `venv/bin/flask users unlock <username>` (`docs/knowledge/ops-runbook.md` → "Service operations"). |
| Gunicorn threads and timeout | step 3 | Keep today's `RB_WORKERS=1 RB_THREADS=4 RB_TIMEOUT=300`; lower `RB_TIMEOUT` only after measuring the long admin routes (`docs/knowledge/ops-runbook.md` → "Gunicorn configuration file (F12-a)"). |
| Off-site backup target and `age` key (D-F12-4) | step 5 | Encrypted backups copied to a place the owner controls; without them the backups stay plain and on this host only. |
| Alert webhook and uptime / heartbeat service (D-F12-5) | step 6 | A private Discord webhook and a free external uptime + heartbeat service; without them nothing alerts. |
| Legal texts: privacy notice, terms, licensing (F12-h) | before opening to users | **Pending**: F12-h is not built; the owner writes or approves the texts (D-F12-7). |
| `SPA_CSP=enforce` | step 7 | Flip after a clean report-only scan; the default stays `report-only`. |
| HSTS | step 8 | Only after every check of step 8 passes; it cannot be undone in browsers. |
| Database roles (D-F12-13) | none for go-live | Today one dedicated non-superuser role owns schema `riftbound` and runs the migrations too; a separate migration role is optional. |
| Several `proxy_pass` lines in the template | step 4 | **Pending owner confirmation** (2026-12-01): `docs/nginx_config` has one `proxy_pass` per location (all to the one upstream) because the body-size and timeout limits are per location; this supersedes the "exactly two `proxy_pass`" clause of `openspec/specs/spa-hosting/spec.md`. The template is only a document the owner applies, so it is reversible. |
| `SECRET_KEY`: keep or new | step 3 | Keeping it keeps everyone signed in; a new one signs every user out once (`docs/knowledge/ops-runbook.md` → "Go-live switch to RB_ENV=production", step 3). |

## 1. DNS and certificate

On the DNS provider and the **Nginx host**:

1. Create the `A` record (and `AAAA` if the Nginx host has IPv6) of `<PUBLIC_HOST>` pointing at the Nginx
   host. Check from any machine: `dig +short <PUBLIC_HOST>` (and `dig +short AAAA <PUBLIC_HOST>`).
2. Install certbot with its nginx plugin (`sudo apt install certbot python3-certbot-nginx`).
3. Get the certificate **without** letting certbot edit the configuration (the template already has the TLS
   lines; `certbot --nginx` without `certonly` would add `options-ssl-nginx.conf` and Nginx would refuse the
   duplicate `ssl_*` lines):

   ```bash
   sudo certbot certonly --nginx -d <PUBLIC_HOST>
   sudo certbot renew --dry-run
   systemctl list-timers | grep -i certbot        # automatic renewal is scheduled
   ```

   The files are in `<CERT_DIR>` = `/etc/letsencrypt/live/<PUBLIC_HOST>/` (`fullchain.pem`, `privkey.pem`).
4. Rollback: nothing to undo (an unused certificate is harmless; `sudo certbot delete --cert-name
   <PUBLIC_HOST>` removes it).

## 2. Firewall

Port 5000 of the app host must be reachable **only from the Nginx host**; on the Nginx host only 80 and 443
are public; SSH by key only; PostgreSQL never public.

Example on the **app host** with `ufw` (adapt to the firewall you use):

```bash
sudo ufw status verbose                                        # what is there today
sudo ufw allow OpenSSH                                         # BEFORE enabling ufw, or you lock yourself out
sudo ufw allow from <NGINX_HOST_IP> to any port 5000 proto tcp
sudo ufw deny 5000/tcp
sudo ufw enable                                                # only if it was inactive
sudo ufw status numbered                                       # the allow line is above the deny line
```

Checks:

- From the Nginx host: `curl -s -o /dev/null -w '%{http_code}\n' http://<APP_HOST>:5000/riftbound/api/v1/health`
  → `200`.
- From any other machine: `curl -m 5 http://<APP_HOST>:5000/riftbound/api/v1/health` → times out or is
  refused.
- On the app host: `sudo ss -ltnp | grep 5432` → PostgreSQL listens on the loopback or a private address
  only, never on a public one.

Rollback: `sudo ufw status numbered`, then `sudo ufw delete <number>` of the rule to remove. Deleting the
`deny` rule opens port 5000 to everyone again: do it only to restore the previous state.

## 3. Environment file and `RB_ENV=production`

Follow `docs/knowledge/ops-runbook.md` → "Go-live switch to RB_ENV=production", steps 1 to 10, in that order.
In short: list the names `flask config check` and `.env` need, create the service environment file (mode
640, owner root, group = the service user) with `RB_ENV=production`, the same `TOTP_ENCRYPTION_KEY` as
`.env` (a new one breaks every user's two-factor authentication), `RB_BIND=0.0.0.0:5000`, `RB_WORKERS=1`,
`RB_THREADS=4`, `RB_TIMEOUT=300` and the image and avatar folders; check it with `flask config check`
(`Result: 0 FAIL, ... (RB_ENV=production)`) and Gunicorn's `--print-config`; install the drop-in of
`docs/systemd/rbapp.service.d/production.conf.example`; restart; verify.

- In production the cookies are `Secure`: the public URL must already be served over HTTPS. If the current
  proxy does not serve HTTPS for the URL the users open, do step 4 first.
- From now on run the deploy script with `--env-file <service environment file>`
  (`docs/knowledge/ops-runbook.md` → "Deploy script (F12-c)").
- Keep `.env` until every timer unit reads the same `EnvironmentFile=` (go-live step 9).

Rollback: go-live step 10 (the old drop-in back, `daemon-reload`, restart; `.env` was never changed).

## 4. Nginx: install the template

On the **Nginx host**. The template is `docs/nginx_config` (copy the file from the repository to the Nginx
host; it holds no secret). What it does, and why each number: the comments in the file.

| Location | `client_max_body_size` | Source in the code |
|---|---|---|
| every request (server default) | `1m` | JSON bodies (no route needs more) |
| `= /riftbound/api/v1/me/avatar` | `6m` | `app/services/avatars.py` `MAX_BODY_BYTES` = 5 MB + 64 KB, refused before it is read |
| `~ /riftbound/api/v1/admin/(cards/<set>/<id>\|products/<id>)/image` | `11m` | `app/services/image_upload.py` `MAX_FILE_MB` = 10 (F13-h) + multipart framing |
| `= /riftbound/api/v1/collection/import/preview` | `3m` | `app/services/collection_import.py` `MAX_BYTES` = 2 MB of CSV text inside a JSON string |
| `~ /riftbound/api/v1/decks/import(/preview)` | `128k` | `app/schemas/validators.py` `DECK_TEXT_MAX_BYTES` = 64 KB of text inside a JSON string |

`proxy_read_timeout` is 60 s everywhere except `POST /admin/riot/changes/bulk`,
`POST /admin/cardmarket/auto-match/preview|apply` and `GET /admin/cardmarket/review` (300 s: the finding of
F12-c). Rate-limit zones `rb_auth`, `rb_mfa`, `rb_2fa`, `rb_reauth`, `rb_apikey`, `rb_public` are a global
net in front of the app's own per-worker limits. The app sets the security headers and the CSP; Nginx does
not.

1. Keep a copy of the live site file outside the Nginx folders (it is the rollback):
   `sudo cp -a /etc/nginx/sites-available/<live site> <a safe folder>/<live site>.pre-golive`.
2. Put the template in place and replace the four placeholders `<PUBLIC_HOST>`, `<APP_HOST>`, `<CERT_DIR>`,
   `<NGINX_LOG_DIR>` (`sudoedit /etc/nginx/sites-available/riftbound`). Check none is left:
   `grep -n '<[A-Z_]*>' /etc/nginx/sites-available/riftbound` → no output.
3. Logs: `sudo install -d -m 750 <NGINX_LOG_DIR>` (owned as your distribution's other Nginx logs), then the
   logrotate file from the comment block of the template (`/etc/logrotate.d/riftbound-nginx`, daily, 14 days);
   `sudo logrotate -d /etc/logrotate.d/riftbound-nginx` shows what it would do.
4. Switch the sites: the new file defines the zone `rb_auth` and its `map`, like the old template did, so
   Nginx refuses both enabled at once. `sudo rm /etc/nginx/sites-enabled/<live site>` (the link only; the file stays) and
   `sudo ln -s /etc/nginx/sites-available/riftbound /etc/nginx/sites-enabled/riftbound`. If the live site
   also serves other names or paths, merge only the `<PUBLIC_HOST>` parts instead.
5. `sudo nginx -t` → `syntax is ok` and `test is successful`. Anything else: fix it before the reload.
6. `sudo systemctl reload nginx`.
7. Checks from any machine:
   - `curl -sI http://<PUBLIC_HOST>/riftbound/app/` → `301` with `Location: https://<PUBLIC_HOST>/riftbound/app/`.
   - `curl -sI <URL>/riftbound/app/` → `200`; `Server: nginx` with no version; one `X-Request-ID` (32 hex);
     exactly one `X-Frame-Options` and one `X-Content-Type-Options`
     (`curl -sI <URL>/riftbound/app/ | grep -ci '^x-frame-options'` → `1`); `Referrer-Policy`,
     `Permissions-Policy` and `Content-Security-Policy-Report-Only` (or `Content-Security-Policy` after
     step 7).
   - `curl -s -o /dev/null -w '%{http_code}\n' <URL>/riftbound/api/v1/health` → `200`.
   - Compression: `curl -sI -H 'Accept-Encoding: gzip' <URL>/riftbound/app/assets/<any .js file>` →
     `Content-Encoding: gzip`.
   - Body limit: `head -c 2000000 /dev/zero | curl -s -o /dev/null -w '%{http_code}\n' -X POST
     --data-binary @- <URL>/riftbound/api/v1/collection` → `413` (Nginx, before the app).
   - TLS: `openssl s_client -connect <PUBLIC_HOST>:443 -servername <PUBLIC_HOST> -tls1_1 </dev/null` fails;
     the same with `-tls1_2` and `-tls1_3` connects.
   - Logs: `sudo tail -n 5 <NGINX_LOG_DIR>/riftbound.access.log` → lines `... "GET /riftbound/app/ HTTP/..."
     200 ... request_id=<32 hex>`, never a `?` query string; the app's journal line of the same request has
     the same `request_id`.
8. Sign in through the app and save something (a POST): it works (CSRF needs `Host`, `X-Forwarded-Proto` and
   the browser's `Referer`).

Rollback: `sudo rm /etc/nginx/sites-enabled/riftbound`, `sudo ln -s /etc/nginx/sites-available/<live site>
/etc/nginx/sites-enabled/<live site>` (restore the file from `<a safe folder>` if it changed), `sudo nginx -t`,
`sudo systemctl reload nginx`.

## 5. Backups and the restore drill

Follow `docs/knowledge/ops-runbook.md` → "Backups (F12-d)": the settings and the `age` key
("Encryption key (age)"), the off-site target ("Off-site copy"), then "Switch from the nightly timer (owner
steps)" (install `riftbound-backup-daily|weekly|prune`, one run of each by hand, then switch off
`riftbound-backup.timer`). Then run the drill of `docs/knowledge/ops-runbook.md` → "Restore drill
(`restore_check`)" once with the newest encrypted dump and files archive (`Result: passed`), drop the scratch
database and record the date in `state.md`. Repeat the drill every quarter.

Rollback: `docs/knowledge/ops-runbook.md` → "Backups (F12-d)" → its "Rollback" (the nightly timer back).

## 6. Monitoring and alerts

Follow `docs/knowledge/ops-runbook.md` → "Monitoring and alerts (F12-e)":

1. The webhook: `docs/knowledge/ops-runbook.md` → "Discord webhook (owner)" (`ALERT_WEBHOOK_URL` in the
   service environment file; the test alert arrives).
2. The external checks: `docs/knowledge/ops-runbook.md` → "External uptime and heartbeat checks (owner,
   F12-R18)": an uptime check of `<URL>/riftbound/api/v1/health` every 5 minutes (it goes through DNS, TLS and
   Nginx) and one heartbeat per job (`HEARTBEAT_URL_<KIND>`, `BACKUP_HEARTBEAT_URL`).
3. The units: `docs/knowledge/ops-runbook.md` → "Install the units (owner)": `riftbound-alert@.service`,
   `riftbound-check-host.{service,timer}` with `--cert-host <PUBLIC_HOST>` and `--url`, and `OnFailure=` on
   every job and backup unit.

Rollback: the "Rollback" of that section (disable the timer, unset the variables).

## 7. Content Security Policy: scan, then enforce

The app sends its policy in report-only mode today. Follow `docs/knowledge/ops-runbook.md` → "Content
Security Policy enforcing (F12-b)": scan in report-only, flip, scan again.

Headless scan (Playwright, on **your computer**, not on the server and not in the repo's virtual
environment):

1. Once: `python3 -m venv <a scratch folder>/venv && <a scratch folder>/venv/bin/pip install playwright &&
   <a scratch folder>/venv/bin/python -m playwright install chromium`.
2. Save this as `<a scratch folder>/csp_scan.py`:

   ```python
   """Visit routes and print every CSP violation: securitypolicyviolation events + console lines."""
   import sys
   from playwright.sync_api import sync_playwright

   BASE = sys.argv[1].rstrip('/')            # <URL>
   STATE = sys.argv[2] or None               # signed-in storage state file, or "" signed out
   ROUTES = sys.argv[3:]
   HOOK = """window.__csp = [];
   document.addEventListener('securitypolicyviolation', e => window.__csp.push(
     e.disposition + ' ' + e.effectiveDirective + ' ' + e.blockedURI));"""

   found = 0
   with sync_playwright() as p:
       browser = p.chromium.launch()
       for width in (1280, 390):
           context = browser.new_context(storage_state=STATE, viewport={'width': width, 'height': 900})
           context.add_init_script(HOOK)
           for route in ROUTES:
               page, lines = context.new_page(), []
               page.on('console', lambda m, lines=lines: lines.append(m.text)
                       if 'Refused to' in m.text or 'Content Security Policy' in m.text else None)
               page.goto(BASE + route, wait_until='networkidle')
               page.wait_for_timeout(3000)       # the register captcha needs a few seconds
               lines += page.evaluate('window.__csp')
               for line in lines:
                   print(f'{width}px {route}: {line}')
               found += len(lines)
               page.close()
           context.close()
       browser.close()
   print(f'Result: {found} violation(s)')
   sys.exit(1 if found else 0)
   ```

3. Signed out:
   `<a scratch folder>/venv/bin/python <a scratch folder>/csp_scan.py <URL> "" /riftbound/app/login
   /riftbound/app/register /riftbound/app/assets/missing.js /riftbound/nope` (add `/riftbound/app/d/<slug>`
   of a shared deck when one exists).
4. Signed in: save a session once with a visible browser,
   `<a scratch folder>/venv/bin/python -m playwright open --save-storage=<a scratch folder>/state.json
   <URL>/riftbound/app/login` (sign in as an admin, with the 2FA code, then close the window), then run the
   script with `<a scratch folder>/state.json` and every signed-in and admin route of the runbook's list
   ("Routes to visit"). The two-factor set-up QR and the avatar preview are opened by hand (DevTools console)
   as the runbook says. `state.json` holds a live session cookie: keep it private, sign that device out in
   `/riftbound/app/account/security` after the scan and delete the file.
5. Clean = `Result: 0 violation(s)` for every run (report-only lines start with `[Report Only]`). A
   violation: report the directive and the blocked URL to the planner; do not flip.

Flip: add `SPA_CSP=enforce` to the service environment file, `flask config check` (`OK   SPA_CSP`), restart,
check the headers and scan again (runbook steps 2 to 6); every page must still work (sign in, register with
the captcha, images, fonts, install prompt, update toast).

Rollback: remove the `SPA_CSP=enforce` line and restart (back to report-only); `SPA_CSP=off` is the kill
switch.

## 8. Final go-live checklist

Run it after steps 1-7, on `<URL>`, and record the result in `state.md` (unit F12-j). OAuth and push
notifications do not exist, so they are not checked.

- [ ] `flask config check` with the service environment file: `Result: 0 FAIL` (`RB_ENV=production`).
- [ ] Sign in with an account **without** 2FA; sign out. Sign in with an account **with** 2FA: password, then
      the code at `/riftbound/app/login/2fa`; a recovery code works once
      (`docs/knowledge/ops-runbook.md` → "Two-factor sign-in (F9-e)").
- [ ] Register a throwaway account at `/riftbound/app/register`: the captcha says verified and the account
      is created; then `venv/bin/flask users block <throwaway>`.
- [ ] Upload an avatar in `/riftbound/app/account/profile`; it shows; a private window gets 401 for its URL.
- [ ] Collection: export (RBAPP format), then import the same file (preview, then commit with nothing new).
- [ ] Prices: today's `daily_prices` job is `success` (`venv/bin/flask jobs list`, or Admin → Cardmarket;
      `docs/knowledge/ops-runbook.md` → "Daily Cardmarket load (F4-b)"), and a card shows today's price.
- [ ] A forced failure raises an alert in the channel (`docs/knowledge/ops-runbook.md` → "Install the units
      (owner)", step 7).
- [ ] A backup restored into the scratch database: `Result: passed` (step 5), scratch database dropped.
- [ ] Certificate and headers: `curl -sI <URL>/riftbound/app/` → `200`, `Server: nginx` (no version),
      `X-Request-ID`, one `X-Frame-Options`, one `X-Content-Type-Options`, `Referrer-Policy`,
      `Permissions-Policy`, the CSP of step 7; `curl -sI http://<PUBLIC_HOST>/` → `301` to HTTPS; the
      `openssl` checks of step 4; `venv/bin/python scripts/check_host.py --cert-host <PUBLIC_HOST>` →
      `OK   tls <PUBLIC_HOST>: expires ...`.
- [ ] Rate limit (F0 4.31): from your computer,
      `for i in $(seq 1 25); do curl -s -o /dev/null -w '%{http_code}\n' -X POST -H 'Content-Type: application/json' -d '{}' <URL>/riftbound/api/v1/auth/login; done | sort | uniq -c`
      → about 11 answers from the app (400, no CSRF token) and the rest `429` from Nginx; your IP is free
      again a minute later.
- [ ] Body limit: the `413` check of step 4.
- [ ] Install the PWA from `<URL>/riftbound/app/` on a phone and a computer; it opens and signs in.
- [ ] Then, and only then, HSTS: uncomment the `Strict-Transport-Security` line of the site file,
      `sudo nginx -t`, `sudo systemctl reload nginx`, `curl -sI <URL>/riftbound/app/` shows it once.

## 9. Rollback map

| Step | Undo |
|---|---|
| 1 DNS and certificate | Point the record back; the certificate can stay. |
| 2 Firewall | `sudo ufw delete <number>` of the new rules (step 2). |
| 3 Environment file | `docs/knowledge/ops-runbook.md` → "Go-live switch to RB_ENV=production", step 10. |
| 4 Nginx | Re-enable the `.pre-golive` site, `nginx -t`, reload (step 4). |
| 5 Backups | `docs/knowledge/ops-runbook.md` → "Backups (F12-d)" → "Rollback". |
| 6 Monitoring | `docs/knowledge/ops-runbook.md` → "Monitoring and alerts (F12-e)" → "Rollback". |
| 7 CSP | Remove `SPA_CSP=enforce`, restart. |
| 8 HSTS | **Cannot be undone** in browsers that saw it: commenting the line out stops sending it, and only `max-age=0` sent over HTTPS clears it in a browser that visits again. Never serve the site over plain HTTP after enabling it. |
| App code | `docs/knowledge/ops-runbook.md` → "Rollback" and the rollback the deploy script prints (`docs/knowledge/ops-runbook.md` → "Deploy script (F12-c)"). |

## 10. After go-live: the first week

- Every day: the alert channel is quiet or each alert is understood; `journalctl -u riftbound-check-host.service
  -n 30 --no-pager` shows `Result: 0 FAIL`; `venv/bin/flask jobs list` shows the daily jobs `success`; one new
  line a night in `<backups folder>/backup.log` and the copy on the off-site target.
- Nginx: `sudo awk '{print $6}' <NGINX_LOG_DIR>/riftbound.access.log | sort | uniq -c` gives the status
  counts (field 6 of the `rb_noquery` format); many `429`, `413` or `502` lines mean a limit or the upstream
  needs a look; `sudo tail <NGINX_LOG_DIR>/riftbound.error.log`.
- App: `journalctl -u rbapp.service --since today --no-pager | grep -c Traceback` → `0`.
- Long requests: read the `duration_ms=` of the auto-match, review and Riot bulk routes in the app's access
  lines (`docs/knowledge/ops-runbook.md` → "Gunicorn configuration file (F12-a)") before changing
  `RB_TIMEOUT` or the 300 s location.
- Disk: `df -h` on the app host (backups and images grow); `sudo certbot renew --dry-run` once.
- After a clean week: HSTS if not done yet (step 8); legal pages (F12-h) before inviting users; the next
  restore drill in three months.
