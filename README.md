# UNBEATABLE

A Windows desktop app that collects your **ManageBac** tasks and **iMath** assignments in one dashboard, and helps you
with iMath problems (step-by-step solutions, answer checking, practice). Everything runs on your computer: no telemetry,
no external servers. Your passwords only ever go to the official login pages.

> **Important status: the ManageBac and iMath page selectors/URLs are NOT filled in yet.**
> I did not invent them. Until `app/site_config.py` is filled in, Sync shows exactly which values are missing.
> See [Updating `site_config.py`](#updating-site_configpy). The maths solver, answer checker and practice mode
> work right now, without any website (use “My own problem…” on the iMath page).

The app name lives in one constant: `APP_NAME` in `app/constants.py`.

## Setup

Python 3.12, Windows 10/11.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
python main.py
```

For development (tests, building the .exe): `pip install -r requirements-dev.txt`.

First start: create a local profile (name + master password; stored only as an argon2id hash). Later starts ask for
the master password, or skip it if you ticked **Remember me**. **Log out (lock)** in the sidebar locks the app and
forgets “remember me”.

## Using it

* **Settings → accounts**: ManageBac (school subdomain, e-mail, password) and iMath (username, password). They are stored
  in Windows Credential Manager under the service name `UNBEATABLE`, never in files, the database or the log.
* **Dashboard**: tasks from both sites, colour-coded (overdue / due within 24 h / due this week), filter by platform and
  subject, search, **Sync now**. The cache is in SQLite, so the dashboard also works offline.
  Optional auto-sync every N minutes and a tray notification when something is due within 24 hours (Settings).
* **iMath → Solve**: parses the problem with SymPy and explains every step in plain English. If it cannot understand a
  problem it says so instead of guessing. **Check my answer** compares symbolically (equivalent forms count, decimals are
  checked against the rounding you typed) and can check your working line by line. **Practice similar problems**
  makes new problems of the same type with different numbers.
* **2-step verification / captcha**: the app never bypasses these. It tells you, you click
  **Log in in a browser window**, finish the login by hand, and the session cookies are saved (encrypted with a key kept in
  Credential Manager) and reused. Automatic background syncs never open a window; they show a tray notice instead.

### Read-only guarantee
Both site modules only read. Inside the browser every request that is not GET/HEAD/OPTIONS is aborted at the network layer
after login (during automatic login only the login form itself may submit). The app never types into iMath; you type your
answers into the app.

## Updating `site_config.py`

`app/site_config.py` is the single file with every URL and CSS selector. All of it is **UNVERIFIED** and the required
values are empty (`# TODO`). To fill them in, send me **one of these per page** (remove personal tokens from URLs):

| Site | Page | Needed |
|------|------|--------|
| ManageBac | confirm the address bar when logged in (is it `<subdomain>.managebac.com`?) | the domain |
| ManageBac | login page | URL + saved HTML or DevTools *Elements* screenshot of the form (e-mail, password, sign-in button) |
| ManageBac | a page that is shown only when logged in | which element can serve as the “logged in” marker (e.g. the account menu) |
| ManageBac | the tasks / assignments list | URL + saved HTML (Ctrl+S, “HTML only”) or Elements screenshot of ONE row; how due dates and statuses are written (3 examples each) |
| ManageBac | one task's page | saved HTML (description + attachments) |
| iMath | site address, login page | URL + form HTML/screenshot, “logged in” marker |
| iMath | open-assignments list | URL + HTML/screenshot of one row incl. the link to the assignment |
| iMath | one assignment's problem page | saved HTML or screenshot of ONE problem (text + image) |
| both | 2FA / captcha | what appears on screen when it is asked (so it can be detected) |

To fill it in yourself: open the page, press **F12**, use the element picker (Ctrl+Shift+C), right-click the element in
*Elements* → *Copy → Copy selector*, and paste it into the matching field. Fields are documented in the file. When a
required value is missing, or a selector matches nothing, the app shows a clear message such as
“iMath: assignment list selector not found — update site_config.py” instead of crashing.

If the site redirects login through a school single-sign-on host, add that host to `extra_login_hosts`; the app only types
credentials on the site's own host and on hosts listed there.

## Tests

```powershell
pytest
```

All tests run offline (the scraper tests use a local fake site on 127.0.0.1 and are skipped if Chromium is missing).
Solver and answer-checker tests are in `tests/test_math.py`.

## Single .exe (PyInstaller)

```powershell
pip install -r requirements-dev.txt
pyinstaller unbeatable.spec --noconfirm
```

Result: `dist\UNBEATABLE.exe` (windowed, ~100 MB). Chromium is **not** bundled: on each computer run
`playwright install chromium` once (from the venv) before the first sync. The app stores its data in
`%APPDATA%\UNBEATABLE` (override with the `UNBEATABLE_HOME` environment variable): `cache.sqlite3`, encrypted `sessions\`,
`images\`, `logs\`.

## Website version (GitHub + Cloudflare Pages)

`web/` is a static website (no server, no build step) that runs the **same maths engine** as the desktop app in the
browser, using Pyodide (Python + SymPy compiled to WebAssembly): **Solve**, **Check answer**, **Practice** and a private
**Dashboard**. Nothing you type is sent anywhere.

What the website does **not** do: log in to ManageBac or iMath. A static site cannot do that safely, and it would mean
handing your school passwords to a server. Logging in and syncing stay in the desktop app. To see your real
assignments on the website, use **Export for web** on the desktop Dashboard, then **Dashboard → Import JSON** on the site.
Imported data is kept only in that browser's localStorage.

Try it locally:

```powershell
python -m http.server 8080 --directory web
```

then open http://localhost:8080 (the first load downloads Python + SymPy from the jsdelivr CDN, about 10-20 s).

### Deploy: open source on GitHub, hosted on Cloudflare Pages

1. Create a GitHub repository and push this project (`.gitignore` already excludes secrets, local data and `claude.md`):

   ```powershell
   git init
   git add .
   git commit -m "UNBEATABLE"
   git branch -M main
   git remote add origin https://github.com/<you>/<repo>.git
   git push -u origin main
   ```

2. Cloudflare dashboard → **Workers & Pages → Create → Pages → Connect to Git**, pick the repository and set:
   * Framework preset: **None**
   * Build command: *(leave empty)*
   * Build output directory: **`web`**

   Every push to `main` then redeploys. `web/_headers` already sets a strict Content-Security-Policy and other security
   headers. Alternative without Git: `npx wrangler pages deploy web`.

3. Optional: set `REPO_URL` at the top of `web/app.js` to show a "Source code" link.

### Keeping the website's engine in sync
The site runs a generated copy of `app/math_engine` stored in `web/mathpkg.json`. After changing anything in
`app/math_engine`, run `python scripts/build_web.py` and commit the result (CI and `pytest` fail if it is stale).
`service.py` is not part of the web copy: the web worker enforces a 30 s timeout itself.

License: MIT (see `LICENSE`).

## Project layout

```
main.py                 entry point (also multiprocessing.freeze_support for the .exe)
app/constants.py        APP_NAME and fixed vocabularies
app/site_config.py      ALL site URLs/selectors (UNVERIFIED)
app/security.py         argon2id master password, remember-me token
app/credentials.py      Windows Credential Manager (keyring)
app/session_store.py    Fernet-encrypted Playwright storage_state
app/db.py, settings.py  SQLite cache and settings
app/scrapers/           base (browser, login, read-only guard), common, managebac, imath, parsing
app/services/           sync (never raises, plain messages), notifier (24 h reminders)
app/math_engine/        parser, solver, checker, working-check, practice, process-isolated worker
app/gui/                PySide6 UI (dark/light), QThread workers
web/                    static website (Pyodide + SymPy), deployed to Cloudflare Pages
scripts/build_web.py    packages app/math_engine into web/mathpkg.json
tests/                  pytest suite
```
