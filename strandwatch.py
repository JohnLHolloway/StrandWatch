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

from PIL import Image

import demo
from monitor import Guard, discover, pause, printer, snapshot
from vision import analyze, calibrate, learn_box

VERSION = '0.5.0-beta.1'
HOME = Path.home() / '.local/share/strandwatch'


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
        self.select(next(iter(cameras)))

    def select(self, camera):
        if camera not in self.cameras:
            raise ValueError('Unknown camera')
        path = self.directory / (camera + '.json')
        config = None
        if self.mode == 'demo':
            config = learn_box(demo.frame(0), [335, 170, 465, 280])
        elif path.exists():
            config = json.loads(path.read_text())
        if self.mode == 'pause' and not config:
            raise ValueError('Calibrate the selected camera in monitor mode first')
        self.camera, self.path, self.config = camera, path, config
        self.frames.clear()
        self.connected = False
        self.last_frame = self.digest = None
        self.reset('Connecting to camera')

    def reset(self, message):
        self.generation += 1
        self.guard = Guard()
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

    def change(self, action, data):
        if self.mode == 'pause':
            raise ValueError('Restart in monitor mode before changing settings')
        if action == 'camera':
            self.select(data['id'])
            return
        if action == 'reset':
            if self.mode != 'demo':
                self.path.unlink(missing_ok=True)
            self.config = None
            self.reset('Draw a box around the filament')
            return
        if action != 'calibrate':
            raise ValueError('Unknown action')
        raw = self.frames.get(data['frame'])
        if not self.connected or raw is None:
            raise ValueError('Frame expired. Freeze a new frame and try again.')
        # Old clients sent a seed click without specifying a detector.
        detector = data.get('detector', 'directional' if 'x' in data else 'single')
        with Image.open(io.BytesIO(raw)) as image:
            if detector == 'single':
                config = learn_box(image.convert('RGB'), data.get('region'))
            elif detector == 'directional':
                x, y = round(data['x']), round(data['y'])
                config = calibrate(image.convert('RGB'), x, y, reverse=data.get('reverse') is True,
                                   region=data.get('region'))
            else:
                raise ValueError('Unknown detection mode')
        if self.mode != 'demo':
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(config))
            tmp.replace(self.path)
        self.config = config
        self.reset('Calibrated — checking strand')

    def status(self):
        config = None if not self.config else {k: self.config.get(k) for k in ('size', 'line', 'width', 'region')}
        if config:
            config['detector'] = self.config.get('detector', 'directional')
        return dict(version=VERSION, mode=self.mode, connected=self.connected, frame=self.number,
                    runout=self.guard.confirmed,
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
        self.result = analyze(image, self.config)
        self.history.append(clipped(image, self.config))
        if self.mode == 'pause':
            if not job_info:
                self.guard = Guard()
                self.job = None
                if not self.message.startswith('Moonraker unavailable'):
                    self.record('Moonraker unavailable — detection disarmed')
                return None
            name, state, paused, duration = job_info
            if duration < self.duration:
                self.guard = Guard()
            self.duration = duration
            self.job = name if state == 'printing' and paused is False else None
        job = self.job if self.mode == 'pause' else 'simulation'
        event = self.guard.update(job, self.result['zones'], now)
        if event == 'runout':
            if self.mode == 'pause':
                self.message = 'Runout — checking print before pause'
                return self.job, self.duration
            self.record('Runout detected — would pause')
        elif event:
            self.record({'lost': 'Strand lost without confirmed direction — check printer',
                         'timeout': 'Slow or stalled transition — check filament',
                         'direction': 'Unexpected direction — check calibration',
                         'uncertain': 'Unclear view — detection disarmed'}[event])
        elif not job:
            self.message = 'Waiting for an active print'
        elif self.config.get('detector') == 'single':
            state = self.result['zones'][0]
            if self.guard.confirmed:
                self.message = 'Runout detected — check filament'
            elif state == 'unknown':
                self.message = 'Check lighting, focus and obstructions'
            elif self.guard.empty_since is not None:
                self.message = f'Confirming absence · {now-self.guard.empty_since:.1f} / 3 s'
            elif state == 'partial':
                self.message = 'Part of the strand is still visible'
            elif self.guard.armed:
                self.message = 'Watching for 3 seconds of clear absence'
            else:
                self.message = 'Waiting for a clear view of loaded filament'
        elif self.guard.armed:
            self.message = 'Following filament tip' if self.guard.phase else 'Watching filament'
        else:
            self.message = 'Waiting for three clear zones'
        return None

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
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'")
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
                frame = parse_qs(path.query).get('frame', [str(watch.number)])[0]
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
    args = parser.parse_args()
    if args.pause and (args.mode == 'demo' or len(args.camera or []) != 1):
        parser.error('--pause requires serve and one explicit, calibrated --camera')
    if args.host not in ('127.0.0.1', 'localhost'):
        parser.error('Use loopback only; forward the port over SSH for remote access')
    os.umask(0o077)
    base = args.moonraker.rstrip('/')
    mode = 'demo' if args.mode == 'demo' else 'pause' if args.pause else 'monitor'
    cameras = {'demo': ('Simulated feeder', None)} if mode == 'demo' else discover(base, args.camera)
    try:
        watch = Watch(mode, base, cameras)
    except ValueError as error:
        parser.error(str(error))
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.watch = watch
        threading.Thread(target=watch.run, daemon=True).start()
        print(f'StrandWatch {VERSION} / {mode} / http://{args.host}:{args.port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
