# StrandWatch

[Pi installation](INSTALL.md) · [Native Klipper sensor](klipper/README.md) · [Optional C270 camera bracket](hardware/c270/) · [MIT](LICENSE)

Draw one box around loaded filament. StrandWatch learns the strand and watches for three seconds of clear absence using a webcam and a local browser dashboard. No printed guide, switches, GPIO, cloud account or trained model. Works with HTTP snapshot feeds and optionally requests a Klipper pause through Moonraker.

**Experimental beta.** Monitor-only by default. Tested with simulated camera frames and mocked printer responses, not validated on a physical print. This is not jam detection or a safety device.

![Single-box monitor with synthetic filament](docs/single-box.png)

## Try the demo without a printer

Python 3.10+ with venv support; Pillow is the only runtime dependency.

~~~sh
git clone https://github.com/JohnLHolloway/StrandWatch.git
cd StrandWatch
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python strandwatch.py demo
~~~

Open **[127.0.0.1:8787](http://127.0.0.1:8787/)**. A simulated runout repeats about every 44 seconds. Open an event to replay it. To try calibration, wait until the blue strand is present, choose Calibrate, drag a box around it and save. Demo mode never contacts a camera or printer. Ctrl+C stops it.

## Use a real camera

On a Pi, see the [service, SSH tunnel, update and uninstall guide](INSTALL.md). For a foreground session use **python strandwatch.py serve** to discover enabled, same-host Moonraker webcams at startup, or specify your snapshot URLs:

~~~sh
python strandwatch.py serve --camera 'http://127.0.0.1/webcam/?action=snapshot'
~~~

Repeat **--camera** for a selector. Only one feed is analyzed at a time. Use an HTTP(S) still image, not an MJPEG stream. The default Moonraker address is http://127.0.0.1:7125. Relative snapshot paths resolve against the host's standard web port. Supply URLs explicitly for external cameras, unusual ports or proxies. No redirects or credential support.

1. **Aim upstream.** Frame a short, straight stretch of opaque filament against a plain, still background. Aim for at least 4 pixels across the strand, with clear space on either side. Leave enough strand below the box for the three-second delay, camera latency and parking. Check the full travel of a rising feeder. Reaiming a shared webcam can disrupt print monitoring.
2. **Calibrate with filament loaded.** Choose Calibrate, draw a box over a short stretch of strand and select **Save box**. No empty reference, seed point or direction is needed. Include one crossing against a plain, evenly lit background with clear space on both sides. Keep the spool, guide and lead screw outside the box. Allow room for normal sway. Minimum size: 48 × 48 camera pixels. If already calibrated, choose Redraw box to change it. Recalibrate after moving the camera or changing material or lighting.
3. **Test while idle.** Use a loose sample to calibrate. Once armed, pull the end out of the box and leave the background clear for at least three seconds. Expect “would pause” and a replay. Try sway, different light and a blocked lens. Do not pull on loaded filament, touch a moving printer or rely on the demo's score for real-world performance.
4. **Observe a supervised print** in monitor mode. Enable browser notifications if supported; the tab must remain open. Confirm the strand stays visible across the whole print. Verify your PAUSE macro independently before considering the [explicit control option](INSTALL.md#camera-and-pause-options).

The original preview/empty/watch prototype has been superseded. Old rectangle calibrations are not imported. Stop any old watcher before starting this version.

### Mainsail

Use the dashboard alongside Mainsail. The optional [navi.json](navi.json) adds a sidebar shortcut on versions supporting [custom navigation](https://docs.mainsail.xyz/features/custom-themes/custom-navigation/). Merge its entry into your theme's .theme/navi.json array; do not overwrite existing links. The URL assumes an active SSH tunnel on the browsing computer. This opens a separate tab, not a native Mainsail panel. Optional [Moonraker Update Manager configuration](moonraker-update.conf) is documented in the installation guide.

## Single box (default)

The camera must see a loaded strand in three fresh frames before arming. StrandWatch samples the box for matching width, color and background. Partial coverage interrupts the timer. The box must match the empty background on every scan for three continuous seconds of fresh frames to fire one event. A duplicate frame restarts the count. A gap over 1.5 seconds, uncertain view or lighting fault disarms it. A new matching strand outside the box can veto an empty vote. Calibration remembers where similar edges already existed outside the box, so a stationary spool rim need not block detection. A strand crossing those edges can be missed; recalibrate when the spool or camera moves. Re-arm by showing loaded filament again.

A camera cannot tell a strand that leaves the entire image from true runout. An obstruction matching the background can also cause a false positive. Check lighting and sway before enabling control. Very dark or washed-out feeds are rejected, including during calibration. A frozen feed can mask runout. Keep supervising.

## Advanced · Three zones

Existing three-zone calibration files keep their original policy. Select **Advanced · Three zones** in Calibrate to use it on a new camera. Optionally draw a region, click the strand, and reverse if the strand feeds up or left. The order below applies only to this method.

![Accelerated synthetic runout, showing the three zones clearing in order](docs/runout.gif)

The detector compares 27 cross sections against calibrated width, local brightness and color. The score is the percentage of scan lines matching filament in accepted zones, **not a probability of runout**. Moderate sway and lighting changes are tolerated; conflicting evidence becomes unknown.

| Observed sequence | Action |
| --- | --- |
| Three fresh frames with all zones present | Arm detection |
| Upstream clears, then middle, then three fully clear frames | Record directional runout; in control mode recheck active job and request pause once |
| Sudden disappearance or missed intermediate stage, six empty frames | Warn only; can be a fast runout or sideways movement |
| Reversed order, prolonged ambiguity, frozen camera, resolution change or connection error | Disarm; require fresh observations |

Samples target 2 Hz. Partial tip transitions get up to 40 samples per crossing, and the sequence has a 120-second limit after the first cleared zone. Very slow, fast or intermittent feeds can be missed. A stationary or cached camera returning identical pixels for 3 seconds is treated as frozen. A changing timestamp or noise can mask a frozen feed. Printed patterns, reflections, translucent filament, tangles, shifting backgrounds and a strand moving out of view can all cause errors.

**The optional [Klipper sensor](klipper/README.md)** adds a native Mainsail toggle, print-scoped arming and local alerts. In this mode only the extension can issue PAUSE; do not combine it with Moonraker control.

**Standalone Moonraker control is opt-in and supervised.** It requires a single explicit calibrated camera and an active unpaused job. Settings are locked during control. The print filename and elapsed time are checked again before POST; this is not an atomic interlock. A pause is verified by reading printer state, never blindly retried. Check the printer immediately if unconfirmed. No resume, heater, motion or firmware commands.

## Privacy and development

Loopback only by default; no login or TLS. Never expose this service to an untrusted network. Use trusted snapshot and Moonraker endpoints. Calibration parameters live under ~/.local/share/strandwatch by camera URL hash. Up to 120 recent preview frames (about 32 MB limit), 20 cropped frames per clip and the last eight events stay in memory. Restart to clear history. No camera footage is uploaded.

The [GitHub Actions template](docs/tests.yml) is not active. To enable CI, copy it to .github/workflows/tests.yml with a GitHub account authorized to manage workflows. It runs on Python 3.10 and 3.13 with read-only repository permissions.

Run **python -m unittest -v** for synthetic vision, policy, HTTP, replay and mocked pause tests. The synthetic source is [demo.py](demo.py). If reporting a detection problem, include lighting, apparent strand width, direction and zone sequence. Check images for private details before sharing.
