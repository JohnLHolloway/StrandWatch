# StrandWatch on a Raspberry Pi

Use a regular Linux account with Python 3.10+, venv/pip support, Git and a working systemd user session (for example, Raspberry Pi OS Bookworm). Log in directly as that user over SSH. Run setup while idle. The standalone monitor requires no root access, global pip install or changes to Klipper, Mainsail, Moonraker or the printer. The optional integrations below require additional setup.

## Pick an installation

- **Try it first:** run the [synthetic demo](README.md#try-the-demo-without-a-printer). No printer required.
- **Monitor a camera:** follow the installer below, open Settings, draw the box and save. No Klipper restart.
- **Replace a filament switch:** follow the [native sensor guide](klipper/README.md). A single box and either multi-zone rule can call the same PAUSE macro after supervised validation. The installer never grants new pause permission. Existing local approval for an unchanged calibration is preserved.
- **Embed Monitor + Settings:** optional [Mainsail integration](integrations/mainsail/README.md) with --mainsail. No changes to Mainsail's compiled assets. Requires nginx setup and trusted clients.

## Install and connect

For the [v1.0.0 download](https://github.com/JohnLHolloway/StrandWatch/releases/tag/v1.0.0), extract the ZIP, enter the extracted folder and run `bash install.sh`. If your extractor removed executable permissions, run `chmod +x install.sh uninstall.sh protect.sh` first. Keep this directory in place. Git and Moonraker updates require the checkout method below instead.

To follow the main branch:

```sh
git clone https://github.com/JohnLHolloway/StrandWatch.git ~/StrandWatch
cd ~/StrandWatch
./install.sh
systemctl --user status strandwatch.service
journalctl --user -u strandwatch.service -n 30 --no-pager
```

The installer creates or reuses `.venv` in the checkout, installs Pillow from `requirements.txt` and enables and restarts `~/.config/systemd/user/strandwatch.service` (honors XDG_CONFIG_HOME). Keep the checkout in place. Calibration and application data live in `~/.local/share/strandwatch`. Keep these private.

The service runs **monitor only** on the Pi's loopback interface. From your computer, replace `pi@printer.local` with your SSH login and leave the tunnel open:

```sh
ssh -N -L 127.0.0.1:8787:127.0.0.1:8787 pi@printer.local
```

Open [StrandWatch](http://127.0.0.1:8787/) in a separate tab alongside Mainsail. Keep using Mainsail for printer controls. No plugin, proxy, port forwarding on your router or printer.cfg edits are required. Do not expose the dashboard to the network.

A user service normally starts at login and can stop after logout. For unattended startup, check `loginctl show-user "$USER" -p Linger`. If allowed by local policy, `loginctl enable-linger "$USER"` keeps **all** your enabled user services available after logout and at boot. This is optional and not done by the installer. If systemctl cannot connect to the user bus, use a normal login session with systemd user services enabled.

## Camera and pause options

By default StrandWatch checks Moonraker at `http://127.0.0.1:7125` for webcam snapshots. To override discovery, supply an existing HTTP(S) **snapshot** URL reachable from the Pi, not the MJPEG stream. Use only trusted endpoints and no credentials: URLs appear in the unit and process list. For example:

```sh
cd ~/StrandWatch
./install.sh --camera 'http://127.0.0.1/webcam/?action=snapshot' --moonraker http://127.0.0.1:7125
```

For an existing [native Klipper extension](klipper/README.md), use ./install.sh --sensor --camera 'http://127.0.0.1/webcam/?action=snapshot' with the correct camera URL. This starts in monitor mode and allows first calibration in the dashboard. It does not install the Klipper module or restart Klipper. Native mode supports exactly one camera.

For standalone monitoring, both URL options are independent. Repeat `--camera` for more cameras. Each install replaces the generated settings; rerun without options to restore defaults.

**Standalone Moonraker pause is never installed by default.** First calibrate the exact snapshot URL, test detection while idle, observe a supervised monitor-only print and independently verify Klipper PAUSE behavior and Moonraker access. If you want to allow actual pause requests, stop the service and opt in for one foreground run with exactly one calibrated camera:

```sh
cd ~/StrandWatch
systemctl --user stop strandwatch.service
.venv/bin/python strandwatch.py serve --host 127.0.0.1 --port 8787 \
  --camera 'http://127.0.0.1/webcam/?action=snapshot' --pause
```

Add `--moonraker URL` if needed. Keep supervising; this is not a safety device. Press Ctrl+C, then run `systemctl --user start strandwatch.service` to return to monitoring.

## Updates and rollback

Update only while idle. Record the previous revision and back up the data directory before changing versions. For a clean checkout tracking main:

```sh
cd ~/StrandWatch
git rev-parse HEAD
systemctl --user stop strandwatch.service
cp -a ~/.local/share/strandwatch "$HOME/strandwatch-backup-$(date +%s)"
git pull --ff-only
./install.sh  # repeat your original camera and Moonraker options, if any
```

**Optional Mainsail updates:** only if you want to change Moonraker configuration, back up `moonraker.conf` and copy the [sample section](moonraker-update.conf) into it. Ensure the base `[update_manager]` section exists once. Restart Moonraker while idle. This assumes Moonraker runs as the same user, with write access to the full, clean main checkout and its venv. Match `origin` to `git remote get-url origin` and adjust both paths if needed. The dev channel follows main commits, not just releases.

Use Mainsail's Update Manager **instead of** the pull above. Stop StrandWatch first. Moonraker can update the checkout and Python dependencies but does not run the installer or manage systemd **user** services. Keep `is_system_service: False`; do not add managed services. Run the installer again with your options after updating, then check status and calibration.

**Rollback:** disable the optional updater section and restart Moonraker while idle before detaching from main. Stop StrandWatch, run `git switch --detach PREVIOUS_SHA` in the checkout using the recorded revision. If needed, move the current data directory aside and restore your backup. Then rerun that revision's installer with your options and recheck monitoring. Use `git switch main` and reinstall before re-enabling updates.

## Uninstall

Undo the [Mainsail integration](integrations/mainsail/README.md) and [Klipper extension](klipper/README.md) first if installed. Disable local approval with ./protect.sh disable before uninstalling a protected native service. Remove any optional Moonraker section and restart Moonraker while idle. Stop any foreground run. From the checkout, run `./uninstall.sh` as the installing user. It stops, disables and removes only the generated user service. The checkout (including .venv) and data directory are retained; remove them manually only if no longer needed. If you enabled lingering solely for this service, undo it with `loginctl disable-linger "$USER"`.
