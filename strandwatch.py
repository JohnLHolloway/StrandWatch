"""StrandWatch local dashboard and single-camera monitoring loop."""
import argparse
from collections import deque
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageEnhance

import demo
from monitor import Guard, discover, pause, printer, snapshot, request
from vision import analyze, calibrate, evaluate_auto, exposure, learn_box, learn_regions

VERSION = '1.1.0-beta.1'
DEFAULTS = dict(brightness=100, contrast=100, sharpness=100, seconds=3, arm_frames=3)
LIMITS = dict(brightness=(60,140), contrast=(60,160), sharpness=(0,200), seconds=(2,10), arm_frames=(3,10))
FILTERS = dict(brightness=ImageEnhance.Brightness, contrast=ImageEnhance.Contrast,
               sharpness=ImageEnhance.Sharpness)


def tuning(values):
    if not isinstance(values, dict) or not values.keys() <= LIMITS.keys() | {'auto'}:
        raise ValueError('Unknown detection settings')
    for key, value in values.items():
        if key == 'auto':
            if type(value) is not bool:
                raise ValueError('AutoVision must be on or off')
            continue
        lo, hi = LIMITS[key]
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError(f'{key} must be a whole number from {lo} to {hi}')
    return {**DEFAULTS, **values}


def adjusted(image, settings):
    if settings.get('auto'):
        return exposure(image)[0]
    for name, filter_type in FILTERS.items():
        if settings[name] != 100:
            image = filter_type(image).enhance(settings[name]/100)
    return image


SENSOR = 'filament_switch_sensor StrandWatch'


def sensor_status(base):
    url = (base + '/printer/objects/query?filament_switch_sensor%20StrandWatch'
           '&print_stats=state,filename&webhooks=state&pause_resume=is_paused'
           '&virtual_sdcard=is_active&idle_timeout=state')
    data = json.loads(request(url))['result']['status']
    if data['webhooks']['state'] != 'ready':
        return None, None, 'Setup needs a ready printer. Check Klipper in Mainsail.'
    stats, sensor = data['print_stats'], data.get(SENSOR)
    job = stats['filename'] if stats['state'] in ('printing', 'paused') else None
    if not isinstance(sensor, dict) or type(sensor.get('enabled')) is not bool:
        return None, job, 'Connect the StrandWatch Klipper extension to finish setup.'
    if (stats['state'] == 'paused' or data['pause_resume']['is_paused'] is not False):
        reason = 'Print paused. Finish or cancel the job before changing the box.'
    elif (stats['state'] not in ('standby', 'complete', 'cancelled') or
          data['virtual_sdcard']['is_active'] is not False or
          data['idle_timeout']['state'] not in ('Idle', 'Ready')):
        reason = 'Printer busy. You can change the box when the printer is idle.'
    elif type(sensor.get('pause_allowed')) is not bool:
        reason = 'Auto-pause status is not clear. Check the sensor in Mainsail.'
    else:
        reason = ''
    return sensor, job, reason


HOME = Path.home() / '.local/share/strandwatch'


def config_id(config):
    if not config:
        return None
    return hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()


def jpeg(image):
    out = io.BytesIO()
    image.save(out, 'JPEG', quality=90)
    return out.getvalue()


def clipped(image, config):
    x1, y1, x2, y2 = config['line']
    pad = max(32, int(config['width'] * 6))
    roi = image.crop((max(0, int(min(x1, x2)) - pad), max(0, int(min(y1, y2)) - pad),
                      min(image.width, int(max(x1, x2)) + pad), min(image.height, int(max(y1, y2)) + pad)))
    if config.get('region'):
        roi = image.crop(config['region'])
    roi.thumbnail((360, 360))
    return jpeg(roi)


class Watch:
    def __init__(self, mode, base, cameras, directory=HOME):
        self.lock = threading.RLock()
        self.mode, self.base, self.cameras = mode, base, cameras
        self.directory = directory
        self.events = deque(maxlen=8)
        self.frames = {}
        self.number = self.generation = 0
        self.camera = None
        self.sensor = self.sensor_path = None
        self._sensor_pause = False
        self.approved = False
        self.sensor_checked = None
        self.sensor_lock = 'Checking printer status…'
        self.source = secrets.token_hex(8)
        self.select(next(iter(cameras)))

    def select(self, camera):
        if camera not in self.cameras:
            raise ValueError('Unknown camera')
        path = self.directory / (camera + '.json')
        config = None
        if self.mode == 'demo':
            config = learn_box(demo.frame(0), [335, 170, 465, 280], auto=True)
            config['tuning'] = tuning({'auto': True})
        elif path.exists():
            config = json.loads(path.read_text())
        if self.mode == 'pause' and not config:
            raise ValueError('Calibrate the selected camera in monitor mode first')
        self.camera, self.path, self.config = camera, path, config
        self.frames.clear()
        self.connected = False
        self.last_frame = self.digest = None
        self.reset('Connecting to camera')

    @property
    def approval_path(self):
        return self.directory / (self.camera + '.approved')

    @property
    def sensor_pause(self):
        return self._sensor_pause or self.approved

    @sensor_pause.setter
    def sensor_pause(self, value):
        self._sensor_pause = value

    def refresh_approval(self):
        if self.mode != 'sensor' or self._sensor_pause:
            return
        previous = self.approved
        self.approved = False
        try:
            if self.config and self.config.get('detector') in ('single','regions'):
                token = self.approval_path.read_text().strip()
                self.approved = token == config_id(self.config)
        except (OSError, UnicodeError):
            pass
        if previous != self.approved:
            self.source = secrets.token_hex(8)
            self.guard = self.new_guard()
            self.record('Auto-pause enabled — waiting for fresh readings' if self.approved
                        else 'Auto-pause off — monitor only')

    def revoke(self):
        if self.mode in ('sensor', 'monitor'):
            self.approval_path.unlink(missing_ok=True)
            self.approved = False

    def new_guard(self):
        return Guard(self.tuning['seconds'], self.tuning['arm_frames'])

    def reset(self, message):
        self.generation += 1
        self.tuning = tuning((self.config or {}).get('tuning', {}))
        self.guard = self.new_guard()
        self.duration = 0
        self.result = self.job = None
        self.message = message
        self.history = deque(maxlen=20)

    def record(self, message):
        self.message = message
        self.events.appendleft((dict(id=secrets.token_hex(6), time=time.strftime('%H:%M:%S'),
                                     message=message, frames=len(self.history)), list(self.history)))
        print(time.strftime('%T'), message, flush=True)

    def offline(self, message):
        if self.connected or self.message != message:
            self.record(message)
            self.reset(message)
        self.connected = False

    def edit_lock(self):
        if self.mode == 'pause' or self._sensor_pause:
            return 'Auto-pause is forced by the service. Restart without --pause or --sensor-pause to edit.'
        if self.mode != 'sensor':
            return ''
        if self.sensor_checked is not None and time.monotonic() - self.sensor_checked > 4:
            return 'Waiting for a fresh printer status. Setup is temporarily locked.'
        return self.sensor_lock

    def change(self, action, data):
        if 'calibration_id' in data and data['calibration_id'] != config_id(self.config):
            raise ValueError('Setup changed in another window. Cancel and reopen settings.')
        if self.mode == 'sensor' and not self._sensor_pause:
            if action not in ('calibrate', 'reset'):
                raise ValueError('The Klipper sensor uses one fixed camera')
            # Do not trust an idle badge from a previous dashboard poll.
            self.refresh_approval()
            self.sync_sensor()
            if self.approved and data.get('disarm') is not True:
                raise ValueError('Confirm that editing will turn off auto-pause until retested')
        lock = self.edit_lock()
        if lock:
            raise ValueError(lock)
        if action == 'camera':
            self.select(data['id'])
            return
        if action == 'reset':
            self.revoke()
            if self.mode != 'demo':
                self.path.unlink(missing_ok=True)
            self.config = None
            self.source = secrets.token_hex(8)
            self.reset('Draw a box around the filament')
            return
        if action != 'calibrate':
            raise ValueError('Unknown action')
        raw = self.frames.get(data['frame'])
        if not self.connected or raw is None:
            raise ValueError('Frame expired. Freeze a new frame and try again.')
        # Old clients sent a seed click without specifying a detector.
        detector = data.get('detector', 'directional' if 'x' in data else 'single')
        settings = tuning(data.get('tuning',self.tuning))
        with Image.open(io.BytesIO(raw)) as raw_image:
            auto = settings.get('auto', False)
            image = raw_image.convert('RGB')
            if not auto:
                image = adjusted(image, settings)
            if detector == 'single':
                config = learn_box(image, data.get('region'), auto=auto)
            elif detector == 'regions':
                config = learn_regions(image, data.get('regions'), data.get('rule'), auto=auto)
            elif detector == 'directional':
                if auto:
                    raise ValueError('Directional tracking requires manual processing')
                x, y = round(data['x']), round(data['y'])
                config = calibrate(image, x, y, reverse=data.get('reverse') is True,
                                   region=data.get('region'))
            else:
                raise ValueError('Unknown detection mode')
        config['tuning'] = settings
        if self.mode != 'demo':
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(config))
            self.revoke()
            tmp.replace(self.path)
        self.config = config
        self.source = secrets.token_hex(8)
        self.reset('Calibrated — checking strand')

    def status(self):
        config = None if not self.config else {k: self.config.get(k) for k in ('size', 'line', 'width', 'region')}
        if config:
            config['detector'] = self.config.get('detector', 'directional')
            if config['detector'] == 'regions':
                config.update(regions=[b['region'] for b in self.config['boxes']], rule=self.config['rule'])
        return dict(version=VERSION, mode=self.mode, connected=self.connected, frame=self.number,
                    edit_lock=self.edit_lock(), tuning=self.tuning, calibration_id=config_id(self.config),
                    runout=self.guard.confirmed, sensor=self.sensor, sensor_pause=self.sensor_pause,
                    camera=self.camera, cameras=[dict(id=k, name=v[0]) for k, v in self.cameras.items()],
                    config=config, result=self.result, message=self.message, armed=self.guard.armed,
                    job=self.job, events=[info for info, _ in self.events])

    def sample(self, image, now, job_info=None):
        digest = hashlib.sha256(image.tobytes()).digest()
        if digest == self.digest:
            self.guard.interrupt()
            if self.connected and self.config and self.config.get('detector') == 'single':
                self.message = 'Waiting for a fresh frame'
            if self.connected and now - self.last_frame >= 3:
                self.offline('Camera frozen — detection disarmed')
            return None
        self.digest, self.last_frame = digest, now
        lo, hi = image.convert('L').getextrema()
        if hi < 16 or lo > 245:
            self.offline('View too dark — check lighting' if hi < 16 else 'View washed out — check exposure')
            return None
        self.connected = True
        self.number += 1
        self.frames[self.number] = jpeg(image)
        while (len(self.frames) > 120 or
               (sum(map(len, self.frames.values())) > 32_000_000 and len(self.frames) > 1)):
            del self.frames[next(iter(self.frames))]
        if not self.config:
            self.message = 'Draw a box around the filament'
            return None
        if list(image.size) != list(self.config['size']):
            if not self.message.startswith('Resolution changed'):
                self.record('Resolution changed — recalibrate')
                self.reset(self.message)
            return None
        # Raw-frame checks above must not be masked by image adjustments.
        if self.config.get('auto'):
            image, self.result = evaluate_auto(image, self.config)
        else:
            image = adjusted(image, self.tuning)
            self.result = analyze(image, self.config)
        self.history.append(clipped(image, self.config))
        if self.mode == 'pause':
            if not job_info:
                self.guard = self.new_guard()
                self.job = None
                if not self.message.startswith('Moonraker unavailable'):
                    self.record('Moonraker unavailable — detection disarmed')
                return None
            name, state, paused, duration = job_info
            if duration < self.duration:
                self.guard = self.new_guard()
            self.duration = duration
            self.job = name if state == 'printing' and paused is False else None
        job = self.job if self.mode == 'pause' else 'simulation'
        evidence = [self.result['vote']] if 'vote' in self.result else self.result['zones']
        if self.config.get('detector') == 'regions' and self.config['rule'] == 'any':
            empty_ids = [i for i,z in enumerate(self.result['zones']) if z == 'empty']
            event = self.guard.single(job, evidence[0], now, empty_ids)
        else:
            event = self.guard.update(job, evidence, now)
        if event == 'runout':
            if self.mode == 'pause':
                self.message = 'Runout — checking print before pause'
                return self.job, self.duration
            if self.mode == 'sensor':
                self.record('Runout detected — ' + ('check Klipper for pause status' if self.sensor_pause
                                                    else 'monitor only; would pause during a print'))
            else:
                self.record('Runout detected — would pause')
        elif event:
            self.record({'lost': 'Strand lost without confirmed direction — check printer',
                         'timeout': 'Slow or stalled transition — check filament',
                         'direction': 'Unexpected direction — check calibration',
                         'uncertain': 'Unclear view — detection disarmed'}[event])
        elif not job:
            self.message = 'Waiting for an active print'
        elif self.config.get('detector') in ('single', 'regions'):
            state = evidence[0]
            if self.guard.confirmed:
                self.message = 'Runout detected — check filament'
            elif state == 'unknown':
                self.message = 'Check lighting, focus and obstructions'
            elif self.guard.empty_since is not None:
                self.message = f'Confirming absence · {now-self.guard.empty_since:.1f} / {self.guard.seconds} s'
            elif state == 'partial':
                self.message = 'Part of the strand is still visible'
            elif self.guard.armed:
                self.message = f'Watching for {self.guard.seconds} seconds of clear absence'
            else:
                self.message = 'Waiting for a clear view of loaded filament'
        elif self.guard.armed:
            self.message = 'Following filament tip' if self.guard.phase else 'Watching filament'
        else:
            self.message = 'Waiting for three clear zones'
        return None

    def publish(self):
        if not self.sensor_path:
            return
        state = 'offline'  # No fresh evidence until a calibrated sample arrives.
        detector = (self.config or {}).get('detector')
        if self.connected and self.result:
            zones = self.result['zones']
            if detector == 'single':
                state = zones[0]
            elif 'vote' in self.result:
                state = self.result['vote']
            elif 'unknown' in zones:
                state = 'unknown'
            else:
                state = zones[0] if len(set(zones)) == 1 else 'partial'
        # Do not extend freshness on a duplicate/cached frame. Only pass
        # evidence, never commands, filenames, URLs, calibration or pictures.
        data = dict(stamp=self.last_frame or 0, source=self.source, state=state,
                    armed=self.guard.armed, confirmed=self.guard.confirmed,
                    allow_pause=self.sensor_pause and detector in ('single','regions'))
        tmp = self.sensor_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data))
        tmp.replace(self.sensor_path)

    def sync_sensor(self):
        try:
            sensor, job, reason = sensor_status(self.base)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            sensor, job, reason = None, None, 'Cannot verify printer status. Check Moonraker in Mainsail.'
        with self.lock:
            if not reason and sensor and sensor.get('pause_allowed') and not self.sensor_pause:
                reason = 'Waiting for the sensor to return to monitor mode.'
            self.sensor_lock, self.sensor_checked = reason, time.monotonic()
            if self.sensor_pause and self.job != job:
                self.guard = self.new_guard()
            if sensor and sensor.get('alert') and (self.sensor or {}).get('sequence') != sensor.get('sequence'):
                self.record(sensor['alert'])
            self.sensor, self.job = sensor, job

    def run(self):
        tick = 0
        while True:
            start = time.monotonic()
            with self.lock:
                generation = self.generation
                url = self.cameras[self.camera][1]
            try:
                image = demo.frame(tick) if self.mode == 'demo' else snapshot(url)
                tick += 1
                job_info = None
                if self.mode == 'pause':
                    try:
                        job_info = printer(self.base)
                    except (OSError, ValueError, TypeError, KeyError):
                        pass
                with self.lock:
                    if generation != self.generation:
                        continue
                    if time.monotonic() - start > 3:
                        self.offline('Camera or printer delayed — detection disarmed')
                        continue
                    action = self.sample(image, time.monotonic(), job_info)
                if action:
                    try:
                        outcome = pause(self.base, *action)
                    except Exception:
                        outcome = 'Pause unconfirmed — check printer now'
                    with self.lock:
                        self.record('Runout: ' + outcome)
            except Exception as error:
                with self.lock:
                    if generation == self.generation:
                        self.offline(f'Camera or analysis unavailable ({type(error).__name__})')
            finally:
                if self.mode == 'sensor':
                    try:
                        with self.lock:
                            self.refresh_approval()
                            self.publish()
                    except OSError:
                        with self.lock:
                            self.offline('Sensor link unavailable — detection disarmed')
                    if tick % 3 == 1 or not self.connected:
                        self.sync_sensor()
            time.sleep(max(0.05, 0.5 - (time.monotonic() - start)))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, kind='application/json', code=200):
        if kind == 'application/json':
            data = json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        parents = "'self'" if getattr(self.server, 'mainsail', False) else "'none'"
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors " + parents)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # A browser may cancel an in-flight image request.

    def allowed(self):
        host = self.headers.get('Host', '').split(':')[0].lower()
        if host not in ('127.0.0.1', 'localhost', self.server.server_address[0]):
            return False
        return self.path == '/' or self.headers.get('Sec-Fetch-Site') not in ('cross-site', 'same-site')

    def do_GET(self):
        if not self.allowed():
            return self.reply({}, code=403)
        path = urlsplit(self.path)
        if path.path == '/':
            return self.reply(Path(__file__).with_name('index.html').read_bytes(), 'text/html; charset=utf-8')
        watch = self.server.watch
        with watch.lock:
            if path.path == '/api/status':
                response = watch.status(), 'application/json'
            elif path.path == '/frame.jpg':
                query = parse_qs(path.query)
                frame = query.get('frame', [str(watch.number)])[0]
                response = watch.frames.get(int(frame) if frame.isascii() and frame.isdigit() and len(frame) < 20 else -1), 'image/jpeg'
            else:
                match = re.fullmatch(r'/events/([a-f0-9]{12})/([0-9]{1,2})[.]jpg', path.path)
                response = None, 'image/jpeg'
                if match:
                    for info, images in watch.events:
                        if info['id'] == match[1] and int(match[2]) < len(images):
                            response = images[int(match[2])], 'image/jpeg'
        if response[0] is None:
            return self.reply({}, code=404)
        if path.path == '/frame.jpg':
            try:
                settings = tuning({k:int(query[k][0]) for k in FILTERS if k in query})
                if 'auto' in query:
                    if query['auto'] not in (['0'], ['1']):
                        raise ValueError('Invalid processing mode')
                    if query['auto'] == ['1']:
                        settings['auto'] = True
            except ValueError:
                return self.reply({'error':'Invalid preview adjustments'}, code=400)
            if settings != DEFAULTS:
                # Do not hold the camera lock during preview processing.
                with Image.open(io.BytesIO(response[0])) as image:
                    response = jpeg(adjusted(image.convert('RGB'),settings)), 'image/jpeg'
        self.reply(*response)

    def do_POST(self):
        if (not self.allowed() or self.headers.get('X-StrandWatch') != '1'
                or self.headers.get_content_type() != 'application/json' or not self.path.startswith('/api/')):
            return self.reply({}, code=403)
        try:
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= 4096:
                raise ValueError('Invalid request size')
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError('Expected a JSON object')
            with self.server.watch.lock:
                self.server.watch.change(self.path[5:], data)
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            return self.reply({'error': str(error)}, code=400)
        except OSError:
            return self.reply({'error': 'Could not save calibration'}, code=500)
        self.reply({'ok': True})


def main():
    parser = argparse.ArgumentParser(description='Local webcam filament monitor')
    parser.add_argument('mode', choices=['serve', 'demo'])
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--camera', action='append', help='HTTP(S) snapshot URL; repeat to add cameras')
    parser.add_argument('--moonraker', default='http://127.0.0.1:7125')
    parser.add_argument('--pause', action='store_true', help='allow confirmed runout to request PAUSE')
    parser.add_argument('--mainsail', action='store_true', help='allow same-origin Mainsail embedding')
    parser.add_argument('--sensor', action='store_true', help='publish to local Klipper virtual sensor')
    parser.add_argument('--sensor-pause', action='store_true', help='allow the virtual sensor to pause')
    args = parser.parse_args()
    if args.sensor_pause and not args.sensor:
        parser.error('--sensor-pause requires --sensor')
    if args.sensor and (args.pause or args.mode != 'serve' or len(args.camera or []) != 1):
        parser.error('--sensor requires serve, one explicit camera and no --pause')
    if args.pause and (args.mode == 'demo' or len(args.camera or []) != 1):
        parser.error('--pause requires serve and one explicit, calibrated --camera')
    if args.host not in ('127.0.0.1', 'localhost'):
        parser.error('Use loopback only; forward the port over SSH for remote access')
    os.umask(0o077)
    base = args.moonraker.rstrip('/')
    mode = 'demo' if args.mode == 'demo' else 'pause' if args.pause else 'monitor'
    if args.sensor:
        mode = 'sensor'
    cameras = {'demo': ('Simulated feeder', None)} if mode == 'demo' else discover(base, args.camera)
    try:
        watch = Watch(mode, base, cameras)
        if args.sensor:
            watch.sensor_path = Path('/run/user') / str(os.getuid()) / 'strandwatch.json'
            if args.sensor_pause and (not watch.config or watch.config.get('detector') not in ('single','regions')):
                parser.error('Set up a box or multiple zones with --sensor before enabling auto-pause')
            watch.sensor_pause = args.sensor_pause
    except ValueError as error:
        parser.error(str(error))
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.watch = watch
        server.mainsail = args.mainsail
        threading.Thread(target=watch.run, daemon=True).start()
        print(f'StrandWatch {VERSION} / {mode} / http://{args.host}:{args.port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
