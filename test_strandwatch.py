import io
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from PIL import Image

import demo
from monitor import Guard, discover, pause
from strandwatch import Handler, Watch, jpeg

CAMERAS = {'a': ('Test camera', 'http://localhost/test')}
JOB = ('part.gcode', 'printing', False, 10)


def sequence(steps):
    guard = Guard()
    fired = []
    for i, step in enumerate(steps):
        zones = [{'P': 'present', 'E': 'empty', '?': 'unknown'}[z] for z in step]
        fired.append(guard.update('part', zones, i / 2))
    return [event for event in fired if event]


class PolicyTests(unittest.TestCase):
    def test_order_and_debounce(self):
        start = ['PPP'] * 3 + ['EPP'] + ['E?P'] * 6 + ['EEP']
        self.assertEqual(sequence(start + ['EEE'] * 2), [])
        self.assertEqual(sequence(start + ['EEE'] * 12), ['runout'])
        self.assertEqual(sequence(['PPP'] * 3 + ['EEE'] * 6), ['lost'])
        self.assertEqual(sequence(['PPP'] * 3 + ['PPE', 'PEE'] + ['EEE'] * 6), ['direction'])
        self.assertEqual(sequence(['PPP'] * 3 + ['???'] * 4 + ['EEE'] * 8), ['uncertain'])

    def test_job_change_or_gap(self):
        for job, now in [('other', 3), (None, 3), ('part', 9)]:
            guard = Guard()
            for t in range(3):
                guard.update('part', ['present'] * 3, t)
            self.assertTrue(guard.armed)
            guard.update(job, ['empty'] * 3, now)
            self.assertFalse(guard.armed)

    @patch('monitor.request')
    def test_camera_discovery(self, request):
        request.return_value = json.dumps({'result': {'webcams': [
            {'snapshot_url': '/cam', 'name': 'Camera 1'},
            {'snapshot_url': 'http://untrusted.invalid/test'},
            {'snapshot_url': '/off', 'enabled': False}]}})
        cameras = discover('http://localhost:7125', [])
        self.assertEqual(list(cameras.values()), [('Camera 1', 'http://localhost/cam')])

    @patch('monitor.request')
    @patch('monitor.printer')
    def test_verify_pause_after_timeout(self, printer, request):
        printer.side_effect = [JOB, ('part.gcode', 'paused', True, 11)]
        request.side_effect = TimeoutError()
        self.assertEqual(pause('http://localhost', JOB[0], 9), 'Pause verified')
        request.assert_called_once_with('http://localhost/printer/print/pause', post=True)

    @patch('monitor.request')
    @patch('monitor.printer', return_value=JOB)
    def test_no_pause_on_job_change_or_elapsed_reset(self, printer, request):
        pause('http://localhost', 'other.gcode', 8)
        pause('http://localhost', JOB[0], 11)
        request.assert_not_called()

    @patch('monitor.time.sleep')
    @patch('monitor.request')
    @patch('monitor.printer', return_value=JOB)
    def test_unconfirmed_not_retried(self, printer, request, sleep):
        self.assertIn('unconfirmed', pause('http://localhost', JOB[0], 8))
        self.assertEqual(request.call_count, 1)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.watch = Watch('monitor', '', CAMERAS, self.path)
        self.watch.sample(demo.frame(0), 0)

    def calibrate(self):
        self.watch.change('calibrate', {'x': 400, 'y': 225, 'frame': 1})

    def test_replay(self):
        self.calibrate()
        watch = Watch('pause', '', CAMERAS, self.path)
        actions = []
        ticks = [1, 2, 3, 46, 50, 57, 60, 67, 72, 74, 76, 80]
        for i, tick in enumerate(ticks):
            with Image.open(io.BytesIO(jpeg(demo.frame(tick)))) as image:
                action = watch.sample(image, i / 2, JOB)
            if action:
                actions.append(action)
        self.assertEqual(actions, [(JOB[0], 10)])
        self.assertFalse(watch.guard.armed)
        with self.assertRaises(ValueError):
            watch.change('reset', {})

    def test_stale_and_reconnect(self):
        self.calibrate()
        for t in range(1, 4):
            self.watch.sample(demo.frame(t), t)
        self.assertTrue(self.watch.guard.armed)
        self.watch.sample(demo.frame(3), 7)
        self.assertFalse(self.watch.connected)
        self.assertFalse(self.watch.guard.armed)
        self.assertEqual(self.watch.events[0][0]['frames'], 3)
        self.watch.sample(demo.frame(4), 8)
        self.assertFalse(self.watch.guard.armed)

    def test_api(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        server.watch = self.watch
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        with urlopen(base + '/api/status') as response:
            self.assertEqual(json.load(response)['mode'], 'monitor')
            self.assertIn("frame-ancestors 'none'",response.headers['Content-Security-Policy'])
        server.mainsail=True
        with urlopen(base + '/') as response:
            self.assertIn("frame-ancestors 'self'",response.headers['Content-Security-Policy'])
        with urlopen(base + '/frame.jpg?frame=1&brightness=80&contrast=115&sharpness=125') as response:
            self.assertNotEqual(response.read(), self.watch.frames[1])
        with urlopen(base + '/frame.jpg?frame=1&auto=1') as response:
            self.assertNotEqual(response.read(), self.watch.frames[1])
        with self.assertRaises(HTTPError) as invalid:
            urlopen(base + '/frame.jpg?frame=1&auto=yes')
        self.assertEqual(invalid.exception.code,400)
        with self.assertRaises(HTTPError) as bad:
            urlopen(base + '/frame.jpg?frame=1&brightness=160')
        self.assertEqual(bad.exception.code,400)
        with self.assertRaises(HTTPError) as error:
            urlopen(base + '/api/reset', data=b'{}')
        self.assertEqual(error.exception.code, 403)
        headers = {'X-StrandWatch': '1', 'Content-Type': 'application/json'}
        data = b'{"x":400,"y":225,"frame":1,"region":[280,55,520,395]}'
        with urlopen(Request(base + '/api/calibrate', data=data, headers=headers)) as response:
            self.assertTrue(json.load(response)['ok'])
        self.assertEqual(self.watch.status()['config']['region'], [280, 55, 520, 395])
        restored = Watch('monitor', '', CAMERAS, self.path)
        self.assertEqual(restored.config['region'], [280, 55, 520, 395])
        restored.sample(demo.frame(2), 2)
        self.assertEqual(restored.result['zones'], ['present'] * 3)
        self.watch.sample(demo.frame(1), 1)
        self.watch.record('Test event')
        event = self.watch.status()['events'][0]['id']
        with urlopen(base + f'/events/{event}/0.jpg') as response:
            self.assertEqual(response.headers['Content-Type'], 'image/jpeg')
        self.watch.change('reset', {})
        self.assertFalse(self.watch.path.exists())
