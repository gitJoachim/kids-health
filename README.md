# Kids Health Log

A small self-hosted app for sick days: log temperature, poop, medicine and anything
else you set up, for as many children as you like. It runs as one Docker container on
your Synology NAS, stores everything in one SQLite file, and needs no internet.

- **Today:** big tiles to log something in a couple of taps, plus the last value of each.
  The medicine tile shows when each medicine was last given and when the gap you set ends.
- **Timeline:** every entry by day; tap one to edit or delete it.
- **Charts:** a line chart for every number (with medicine doses marked underneath),
  and counts per day for everything else.
- **Settings:** children, custom trackers (number, choice, yes/no, text), medicines,
  CSV/PDF export for the paediatrician, PIN.
- Metric units, 24-hour time, DD.MM.YYYY dates, and both `38,5` and `38.5` work.
- Dark mode follows your phone.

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

- **Data:** everything is in `data/kids-health.db`. Include the `docker` shared folder
  in Hyper Backup and you're covered.
- **Updating to a new version:** download the newest image, then recreate the
  container. Your `data` folder is untouched. In Container Manager, open **Image**: when
  `ghcr.io/gitjoachim/kids-health` shows that an update is available, update it, then
  stop and start the `kids-health` project. Over SSH:
  `cd /volume1/docker/kids-health && sudo docker compose pull && sudo docker compose up -d`.
- **Port taken?** In `docker-compose.yml`, change `"8090:8090"` to e.g. `"8091:8090"` and
  restart the project. Then use port 8091.
- **Forgot the PIN?** In `docker-compose.yml`, remove the `#` before `RESET_PIN=true`,
  restart the project, set a new PIN in the app, then add the `#` back and restart again.
  Your entries are kept.
- **Changing the PIN** in Settings logs out other phones; they just enter the new PIN.
- **Security:** the app uses plain HTTP and is meant for your home network or VPN.
  Don't forward port 8090 on your router. If you ever want HTTPS, put it behind
  DSM's reverse proxy (Control Panel → Login Portal → Advanced → Reverse Proxy).

## About the medicine reminders

The gap and "max per 24 h" warnings only use the numbers you type into each medicine.
The app doesn't know any doses itself. Take the numbers from the package leaflet or
your doctor. When you log a dose, the amount is pre-filled with the last amount you
gave that child.

## Under the hood

Python 3.12, FastAPI, SQLite, ReportLab for the PDF, and a plain HTML/JS front end
with no external requests. Font: Atkinson Hyperlegible Next (SIL Open Font License,
see `app/static/fonts/OFL-LICENSE.txt`). The container uses about 50 MB of RAM.
