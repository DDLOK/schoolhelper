# UNBEATABLE

A Windows desktop app that logs in to **ManageBac** and **iMath**, checks them for homework, and shows everything in one
agenda: what is overdue, what is due today, what is coming. It re-checks automatically and warns you from the tray when
something is due within 24 hours. Everything runs on your computer: no telemetry, no external servers. Your passwords
only ever go to the official login pages.

> **Important status: the ManageBac and iMath page selectors/URLs are NOT filled in yet.**
> I did not invent them. Until `app/site_config.py` is filled in, Sync shows exactly which values are missing.
> See [Updating `site_config.py`](#updating-site_configpy).

The app is **read-only**. It never submits, completes or changes anything on either site. "Auto" means it logs in and
checks for new homework by itself (auto-sync); you still do the work yourself.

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

* **Settings → accounts**: ManageBac (school subdomain, e-mail, password) and iMath. iMath has two logins: the **portal**
  login first, then the **student** login. Enter both. They are stored in Windows Credential Manager under the service
  name `UNBEATABLE`, never in files, the database or the log.
* **Homework**: one agenda for both sites. A headline says what needs attention ("1 due in the next 24 hours, 1 overdue"),
  then the work is grouped Overdue, Today, Tomorrow, the rest of the week, Later and No due date. The coloured bar on each
  row is its urgency; click a row for the description, attachments and a link to open it on the site. Filter by site and
  subject, search, **Sync now**. The cache is in SQLite, so it also works offline.
* **Left rail**: one card per site shows whether it is set up, when it last synced, and the single action that fixes a
  problem (add the login, or log in by hand).
* **Auto-sync**: every N minutes (Settings), plus a tray notification when something is due within 24 hours.
* **2-step verification / captcha**: the app never bypasses these. It tells you, you click
  **Log in…**, finish the login by hand in a browser window, and the session cookies are saved (encrypted with a key kept in
  Credential Manager) and reused. Automatic background syncs never open a window; they show a tray notice instead.

### Read-only guarantee
Both site modules only read. Inside the browser every request that is not GET/HEAD/OPTIONS is aborted at the network layer
after login (during automatic login only a login form itself may submit: the portal form, and for iMath the student form).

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
| iMath | site address, **portal** login page | URL + form HTML/screenshot |
| iMath | the **student** login that follows it | HTML/screenshot of that step: is it a new page, or a button that reveals a form? |
| iMath | a page shown only when logged in | “logged in” marker |
| iMath | open-assignments list | URL + HTML/screenshot of one row incl. its due date |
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
The iMath two-step (portal, then student) login is tested against a local fake site too.

## Single .exe (PyInstaller)

```powershell
pip install -r requirements-dev.txt
pyinstaller unbeatable.spec --noconfirm
```

Result: `dist\UNBEATABLE.exe` (windowed, ~100 MB). Chromium is **not** bundled: on each computer run
`playwright install chromium` once (from the venv) before the first sync. The app stores its data in
`%APPDATA%\UNBEATABLE` (override with the `UNBEATABLE_HOME` environment variable): `cache.sqlite3`, encrypted `sessions\`,
`logs\`.

## Website version (GitHub + Cloudflare Pages)

`web/` is a static page (no server, no build step, no scripts from other hosts) with the same homework agenda.
It cannot log in to ManageBac or iMath: a static site cannot do that safely, and it would mean handing your school
passwords to a server. Logging in and syncing stay in the desktop app. To see your real homework on the website, press
**Export for web** in the desktop app, then **Import a file** on the site. Imported data is kept only in that browser's
localStorage. You can also add homework by hand and mark things done there.

The site opens with a **sign-up / log-in screen**. It is a local lock: the name and a salted PBKDF2-SHA256 hash of your password
are stored in this browser only, never the password. It keeps people at the screen out; your homework list in this browser's
storage is not encrypted. "Forgot the password" resets the browser (deletes the profile and everything stored here).

A sidebar holds the pages: **Homework** (the agenda), **Accounts** (add ManageBac, iMath or any other site with a name, optional
username and an https login-page address; iMath has two logins, so it also takes the student username and the student login page; per site: open, due in 24 h, overdue and when it was last imported), **Logins**
(open any saved account's official login page) and **More** (import, export, add by hand, delete everything). The website
cannot log in to the sites for you and never asks for or stores a site password: to log in and check homework automatically,
use **Add account** in the desktop app.

Try it locally:

```powershell
python -m http.server 8080 --directory web
```

then open http://localhost:8080.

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

License: MIT (see `LICENSE`).

## Project layout

```
main.py                 entry point
app/constants.py        APP_NAME and fixed vocabularies
app/site_config.py      ALL site URLs/selectors (UNVERIFIED)
app/security.py         argon2id master password, remember-me token
app/credentials.py      Windows Credential Manager (keyring)
app/session_store.py    Fernet-encrypted Playwright storage_state
app/db.py, settings.py  SQLite cache and settings
app/scrapers/           base (browser, login incl. portal+student, read-only guard), homework, common, parsing
app/services/           sync (never raises, plain messages), agenda (grouping), notifier (24 h reminders)
app/gui/                PySide6 UI (dark/light), QThread workers
web/                    static homework page, deployed to Cloudflare Pages
assets/                 app icon (.ico/.svg); regenerate with scripts/make_icon.py
tests/                  pytest suite
```
