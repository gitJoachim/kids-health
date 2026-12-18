# Kids Health Log

A small self-hosted app for sick days: log temperature, poop, medicine and anything
else you set up, for as many children as you like. It runs as one Docker container on
your Synology NAS, stores everything in one SQLite file, and needs no internet.

- **Today** shows the last value on each tile. While the screen is visible and no form
  is open, it checks for updates every 30 seconds. Tap **Refresh** to check immediately.
  The time beside it shows the last successful sync. If the check fails, the screen
  warns you that the displayed records may be out of date.
- **Timeline:** every entry by day; tap one to edit or delete it.
- **Charts:** a line chart for every number (with medicine doses marked underneath),
  and counts per day for everything else.
- **Settings:** children, custom trackers (number, choice, yes/no, text), medicines,
  CSV/PDF export for the paediatrician, PIN.
- Metric units, 24-hour time, DD.MM.YYYY dates, and both `38,5` and `38.5` work.
- Dark mode follows your phone.

See the [change notes](CHANGELOG.md) for what changed in version 1.1.1.

## Install on the Synology (Container Manager)

GitHub builds and tests the image automatically on every change and publishes it as
`ghcr.io/gitjoachim/kids-health:latest`, so the NAS only downloads it. Nothing is built
on the NAS, and you don't need any of the code there.

1. **Make a folder.** In File Station, create `docker/kids-health`, and inside it an
   empty folder `data`.
2. **Create the project.** Open Container Manager → **Project** → **Create**.
   - Project name: `kids-health`
   - Path: `/docker/kids-health`
   - Source: *Create docker-compose.yml*, then paste the contents of
     [`docker-compose.yml`](docker-compose.yml) from this repository.
   - Skip the Web Station page, then **Done**.

   Container Manager downloads the image (about a minute) and starts it. From then on
   it starts by itself and restarts with the NAS.
3. **Open it:** `http://192.168.178.195:8090` (your NAS address with port 8090).
   Choose a PIN, add your children, then add your medicines under Settings.
4. **Put it on both iPhones:** open the address in Safari → Share → **Add to Home Screen**.
   It then opens like an app. It works at home and over your VPN.

### Using SSH instead

```sh
mkdir -p /volume1/docker/kids-health/data && cd /volume1/docker/kids-health
# put docker-compose.yml here, then:
sudo docker compose up -d
```

### Building the image yourself

Copy the whole repository to `docker/kids-health`, change `image: …` in
`docker-compose.yml` to `build: .`, and run `sudo docker compose up -d --build`.

## Everyday notes

- **Backup and update**. The project keeps its database in the mounted `data` folder.
  Before updating, stop the project and back up the entire folder, including any
  SQLite journal files. Use a separate location for the backup. If the app must
  keep running during a backup, use SQLite’s backup feature to take a snapshot.
- **Installing an update**. Download the new image, then recreate the project’s
  container from the same Compose file and data folder. Keep the `./data:/data`
  mapping. In Container Manager, use the project’s **Build** action after updating
  the image. Over SSH, run these commands from the existing project folder.

  `sudo docker compose pull && sudo docker compose up -d`

  Reload the app on both phones. Check the version at the bottom of **Settings**
  and confirm your latest entries are there. Keep the backup until you have checked.
- **Port taken?** In `docker-compose.yml`, change `"8090:8090"` to e.g. `"8091:8090"` and
  restart the project. Then use port 8091.
- **Forgot the PIN?** In `docker-compose.yml`, remove the `#` before `RESET_PIN=true`,
  restart the project, set a new PIN in the app, then add the `#` back and restart again.
  Your entries are kept.
- **Changing the PIN** in Settings logs out other phones; they just enter the new PIN.
- **Security:** the app uses plain HTTP and is meant for your home network or VPN.
  Don't forward port 8090 on your router. If you ever want HTTPS, put it behind
  DSM's reverse proxy (Control Panel → Login Portal → Advanced → Reverse Proxy).

## Session settings

Sign-ins expire 30 days after login. Set `SESSION_DAYS` under the service’s
environment to change this (1–400 days). The limit also applies to existing
sessions. Changing the PIN signs out the other phones.

For an HTTPS reverse proxy that connects to the app over HTTP, set
`COOKIE_SECURE=true` after confirming both phones can use the HTTPS address.
Restrict direct access to the HTTP port. This flag does not enable TLS.
Leave it unset for direct HTTP on a private network.

If locking fails, keep the phone with you and retry when the NAS is reachable.
Downloaded files stay on the device even after you lock the app.

## About the medicine reminders

The gap and "max per 24 h" warnings only use the numbers you type into each medicine.
The app doesn't know any doses itself. Take the numbers from the package leaflet or
your doctor. The last amount for that child appears as a hint only. Type the
amount each time or explicitly select **Amount unknown**. An incomplete PDF total
means at least one entry has no recorded amount.

The form loads the selected child’s medicine history when you open it. Changing
the time recalculates reminders against nearby entries, including the next entry
for a backdated log. When the clock goes back, you can choose which occurrence
of a repeated time you meant. Times use the phone’s time zone in the app and
`APP_TZ` in exports.

If another phone changes the history while you are logging, the app asks you
to review it before saving. For conflicting edits to the same entry, copy any
notes you want to keep, close the form, refresh and reopen the saved entry.

A medicine’s unit and a tracker field’s type are locked once used. Add a new
medicine or field for a different unit or type. You can hide the old medicine.

## Under the hood

Python 3.12, FastAPI, SQLite, ReportLab for the PDF, and a plain HTML/JS front end
with no external requests. Font: Atkinson Hyperlegible Next (SIL Open Font License,
see `app/static/fonts/OFL-LICENSE.txt`). Reports use DejaVu and, for names in
Devanagari, Noto Sans Devanagari.

### Running tests

From the repository root, use Python 3.12 in a virtual environment and Node 20+
to run the regression tests. Test databases are temporary.

```sh
python -m pip install -r requirements.txt httpx2==2.18.1
python -m unittest discover -s tests -v
node --test tests/medicine.test.js
```

For the optional two-device browser check, install Playwright locally. This test
starts its own server on loopback and takes about 35 seconds.

```sh
python -m pip install playwright
python -m playwright install chromium
python tests/browser_smoke.py
python tests/browser_lock.py
```
