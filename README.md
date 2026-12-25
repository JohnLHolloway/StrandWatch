# StrandWatch

Experimental webcam filament runout detection for Klipper. Watch the bare strand between spool and feeder using a webcam snapshot URL. No markers, printed guides, GPIO, cloud service or firmware changes. **Monitor-only by default.** No real-printer accuracy claims yet.

## Try it on a Pi

Use Python 3.10+ with venv support. Run from the same directory throughout. The default snapshot URL is http://127.0.0.1/webcam/?action=snapshot. For another camera, add `--camera 'http://HOST/path/to/snapshot'` to every command. Use trusted local endpoints only, not an MJPEG stream.

~~~sh
git clone https://github.com/JohnLHolloway/StrandWatch.git
cd StrandWatch
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python strandwatch.py preview
~~~

1. Open **preview.png**. Aim at a roughly vertical stretch of filament against an existing, stationary, contrasting background. Get at least 3–4 pixels across the strand. Keep the feeder, spool and moving parts outside the detection rectangle. On printers with a rising feeder, check the path from bottom to top. If the strand swings out of frame, this approach cannot distinguish that from runout.
2. Pick a box in image pixels (left, top, width, height), wide enough for normal sway and at least five strand widths across. The numbers below are examples. Run preview again to see a green outline.
3. With the printer idle and the strand **out of the box**, capture the background. Do not move the camera. Set --width to the strand thickness in pixels, not millimeters.

~~~sh
python strandwatch.py preview --box 580 200 80 64
python strandwatch.py empty --box 580 200 80 64 --width 4
python strandwatch.py watch
~~~

4. While idle, move a loose piece of filament through the box. Look for **present → armed**, then **empty → RUNOUT: would pause** when removed. Repeat with normal sway and lighting changes. Ctrl+C stops the monitor. Recalibrate after changing framing or lighting. Local preview and calibration files are ignored by Git; don't publish them.
5. Run monitor-only through a supervised print before considering control. Verify your Klipper PAUSE macro and Moonraker permissions independently. Only then opt in with **python strandwatch.py watch --pause**. Defaults to http://127.0.0.1:7125 (override with --moonraker). No resume, heater or motion commands. Keep supervising the printer.

## How it decides

Each row is compared with the empty reference using maximum RGB channel difference. A narrow band of changed pixels votes present; a close match votes empty. At least 80% of rows must agree. Other frames are unknown. This is a presence test, not strand identification or motion tracking.

Three consecutive present samples arm detection. Five consecutive empty samples fire once until rearmed. Polling waits 0.5 seconds between iterations plus camera and network time. Leave enough filament upstream for that delay and the printer's pause behavior. Unknown or byte-identical consecutive frames interrupt the count. Errors disarm detection. In control mode only an active, unpaused print can arm; the filename and state are checked again before requesting a pause. A failed pause is not automatically retried.

A jam, a trapped spool end, transparent material, shadows, changing exposure, stale camera feeds or a shifting background can fool or disable detection. A different object can look like filament. This is not a safety device. Reaiming a shared print camera can also prevent other monitoring software from seeing the bed.

## Tests

Run **python -m unittest -v** for synthetic image, debounce and mocked Moonraker checks. No printer required.
