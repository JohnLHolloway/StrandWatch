# StrandWatch

[Install](INSTALL.md) · [Native Klipper sensor](klipper/README.md) · [Embedded Mainsail pages](integrations/mainsail/README.md) · [Optional C270 camera bracket](hardware/c270/) · [MIT](LICENSE)

Turn a webcam into a virtual filament runout sensor. Draw one box around loaded filament or combine two to four independent zones. Tune the live image and timing, review events, then opt into your existing Klipper PAUSE macro. No GPIO, cloud account or trained model. Monitoring runs locally on the Pi, even with the dashboard closed.

**[Download v1.0.0](https://github.com/JohnLHolloway/StrandWatch/releases/tag/v1.0.0)** · New installations start in monitor-only mode. Live filament presence and Mainsail integration have been verified. Automatic pausing has been tested with simulated runouts, not a physical runout during a print. Validate your setup under supervision before enabling it. This is not jam detection or a safety device.

![Monitor with two zones on a synthetic camera](docs/monitor.png)

**[Monitor and Settings](integrations/mainsail/README.md)** can open inside Mainsail using the optional same-origin nginx integration. The standard install works independently and needs no changes to the printer. [See the settings preview](docs/settings.png).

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

Open **[127.0.0.1:8787](http://127.0.0.1:8787/)**. A simulated runout repeats about every 44 seconds. Open an event to replay it. To try calibration, wait until the blue strand is present, choose Settings, drag a box around it and save. Demo mode never contacts a camera or printer. Ctrl+C stops it.

## Use a real camera

On a Pi, see the [service, SSH tunnel, update and uninstall guide](INSTALL.md). For a foreground session use **python strandwatch.py serve** to discover enabled, same-host Moonraker webcams at startup, or specify your snapshot URLs:

~~~sh
python strandwatch.py serve --camera 'http://127.0.0.1/webcam/?action=snapshot'
~~~

Repeat **--camera** for a selector. Only one feed is analyzed at a time. Use an HTTP(S) still image, not an MJPEG stream. The default Moonraker address is http://127.0.0.1:7125. Relative snapshot paths resolve against the host's standard web port. Supply URLs explicitly for external cameras, unusual ports or proxies. No redirects or credential support.

1. **Aim upstream.** Frame a short, straight stretch of opaque filament against a plain, still background. Aim for at least 4 pixels across the strand, with clear space on either side. Leave enough strand below the box for the three-second delay, camera latency and parking. Check the full travel of a rising feeder. Reaiming a shared webcam can disrupt print monitoring.
2. **Calibrate with filament loaded.** Choose **Set up detection**, draw a box over a short stretch of strand and select **Save box**. No empty reference, seed point or direction is needed. Include one crossing against a plain, evenly lit background with clear space on both sides. Keep the spool, guide and lead screw outside the box. Allow room for normal sway. Minimum size: 48 × 48 camera pixels. To recalibrate, select **Edit detection**, then drag a replacement or save the same box to relearn it. Cancel leaves your existing calibration untouched. Recalibrate after moving the camera or changing material or lighting.
3. **Test while idle.** Use a loose sample to calibrate. Once armed, pull the end out of the box and leave the background clear for at least three seconds. Expect “would pause” and a replay. Try sway, different light and a blocked lens. Do not pull on loaded filament, touch a moving printer or rely on the demo's score for real-world performance.
4. **Observe a supervised print** in monitor mode. Enable browser notifications if supported; the tab must remain open. Confirm the strand stays visible across the whole print. Verify your PAUSE macro independently before considering the [explicit control option](INSTALL.md#camera-and-pause-options).

The original preview/empty/watch prototype has been superseded. Old rectangle calibrations are not imported. Stop any old watcher before starting this version.

### Mainsail

Use the dashboard alongside Mainsail. The optional [navi.json](navi.json) adds a sidebar shortcut on versions supporting [custom navigation](https://docs.mainsail.xyz/features/custom-themes/custom-navigation/). Merge its entry into your theme's .theme/navi.json array; do not overwrite existing links. The URL assumes an active SSH tunnel on the browsing computer. This opens a separate tab, not a native Mainsail panel. Optional [Moonraker Update Manager configuration](moonraker-update.conf) is documented in the installation guide.

## Editing detection

The default setup needs just one box. To adjust it while idle, choose **Edit detection**. The picture freezes for editing, but analysis continues on the previous settings until you save. Select **Refresh image** if the frame expires. **Clear setup** removes the camera calibration after confirmation.

- **Single box:** draw around one strand. Save directly to learn it again.
- **Multiple zones** (monitor or pause): draw 2–4 separate boxes, preferably at different heights along the same strand. Tap a numbered zone and drag to replace it. Select **+ Add zone** to draw another. Choose **All zones are empty** for confirmation across the entire path, or **Any zone is empty** for an earlier alert. All must first show filament to arm. The rule must hold for the confirmation interval. With Any, the same zone must stay empty throughout; alternating gaps cannot add up. Unknown or partial readings interrupt confirmation. A matching strand elsewhere in the frame can veto absence. Each zone is evaluated independently; these are not arbitrary scripts.
- **Directional tracking:** follow the tip through a fixed sequence of three bands. This is distinct from user-drawn zones.

**AutoVision (1.1 beta)** is the dashboard default for new boxes. Existing setups stay in Manual until you choose Settings → AutoVision and save a loaded frame. Automatic brightness and contrast adjust locally; adaptive edges measure width and angle against a fixed background reference instead of requiring a particular spool color. No background learning during a print. Monitor shows the weakest zone’s RGB separation (largest channel difference, 0–255), median strand width and current adjustments. These describe visibility, not runout probability.

Always check the loaded reading after a spool change. Translucent material or a strand indistinguishable from the wall can look empty. Use a plain contrasting background, test removal and return, and keep pausing off until verified. An uncertain view disarms the detector. Automatic processing is not available for directional tracking.

**Manual** previews brightness, contrast and sharpness locally, without changing the webcam or its other consumers. 100% is neutral. Save relearns every box with those adjustments. Start with three loaded frames to arm (3–10) and three seconds to confirm (2–10). Longer windows reject brief gaps but leave less time to park. Directional mode uses its own ordered transition timing.

With the native sensor, save and clear require a fresh idle printer check. Once physically tested, use **./protect.sh enable** on the host for single or multiple zones. Approval persists across boots for the exact camera and calibration. Saving changes or clearing setup requires explicit disarming and retesting. Legacy forced pause flags lock editing. Browser access alone cannot grant automatic pause permission. Local in-page alerts work on HTTP while this tab is open. Desktop notifications require a supported secure browser context and permission.

## Single box (default)

The camera must see a loaded strand in three fresh frames by default before arming. StrandWatch samples the box for matching width and background, plus color in Manual mode. Partial coverage interrupts the timer. The box must match the empty background on every scan for the entire confirmation interval to fire one event. A duplicate frame restarts the count. A gap over 1.5 seconds, uncertain view or lighting fault disarms it. A new matching strand outside the box can veto an empty vote. Calibration remembers where similar edges already existed outside the box, so a stationary spool rim need not block detection. A strand crossing those edges can be missed; recalibrate when the spool or camera moves. Re-arm by showing loaded filament again.

A camera cannot tell a strand that leaves the entire image from true runout. An obstruction matching the background can also cause a false positive. Check lighting and sway before enabling control. Very dark or washed-out feeds are rejected, including during calibration. A frozen feed can mask runout. Keep supervising.

## Advanced · Three zones

Existing three-zone calibration files keep their original policy. Select **Directional tracking** in Settings to use it on a new camera. Optionally draw a region, click the strand, and reverse if the strand feeds up or left. The order below applies only to this method.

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
