"""Runout policy and small, bounded network adapters. No writes except PAUSE."""
import hashlib
import io
import json
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PIL import Image


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, post=False):
    if urlsplit(url).scheme not in ('http', 'https'):
        raise ValueError('HTTP(S) only')
    req = Request(url, data=b'' if post else None, headers={'Cache-Control': 'no-cache'})
    with build_opener(NoRedirect).open(req, timeout=3) as response:
        data = response.read(8_000_001)
        if len(data) > 8_000_000:
            raise ValueError('Response exceeds 8 MB')
        return data


def snapshot(url):
    with Image.open(io.BytesIO(request(url)), formats=['JPEG', 'PNG', 'WEBP']) as image:
        if image.width * image.height > 9_000_000:
            raise ValueError('Camera resolution too high')
        return image.convert('RGB')


def camera_id(url):
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def discover(base, urls):
    # Only configured URLs or Moonraker snapshots pointing at its own host.
    if urls:
        return {camera_id(url): (f'Camera {i}', url) for i, url in enumerate(urls, 1)}
    host = urlsplit(base)
    root = f'{host.scheme}://{host.hostname}/'
    cameras = {}
    try:
        for item in json.loads(request(base + '/server/webcams/list'))['result']['webcams']:
            if not item.get('enabled', True) or not item.get('snapshot_url'):
                continue
            url = urljoin(root, item['snapshot_url'])
            parsed = urlsplit(url)
            if parsed.hostname == host.hostname and parsed.scheme in ('http', 'https'):
                cameras[camera_id(url)] = (str(item.get('name') or 'Webcam'), url)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    url = root + 'webcam/?action=snapshot'
    return cameras or {camera_id(url): ('Default webcam', url)}


class Guard:
    """Require fresh evidence from a single active print. Never infer motion from absence."""
    def __init__(self, seconds=3, arm_frames=3):
        self.seconds, self.arm_frames = seconds, arm_frames
        self.clear_windows = {}
        self.job = None
        self.armed = False
        self.good = self.missing = self.uncertain = 0
        self.phase = 0
        self.last = self.started = None
        self.empty_since = None
        self.confirmed = False

    def reset(self):
        self.__init__(self.seconds, self.arm_frames)

    def interrupt(self):
        # A duplicate is not fresh evidence, even before the camera timeout.
        self.empty_since = None
        self.clear_windows.clear()
        self.good = self.missing = 0

    def single(self, job, state, now, empty_ids=None):
        if not job or self.job != job or (self.last is not None and now-self.last > 1.5):
            self.reset()
        self.job, self.last = job, now
        if not job:
            return None
        if state != 'empty':
            self.clear_windows.clear()
        if state == 'present':
            self.empty_since = None
            self.confirmed = False
            self.good += 1
            if self.good >= self.arm_frames:
                self.armed = True
            return None
        self.good = 0
        if state == 'partial':
            self.empty_since = None
            return None
        if state != 'empty':
            previous = self.armed
            self.reset()
            return 'uncertain' if previous else None
        if not self.armed:
            return None
        # ANY requires one continuously empty zone, not a series of
        # unrelated gaps that alternate between different zones.
        ids = (0,) if empty_ids is None else empty_ids
        self.clear_windows = {i:self.clear_windows.get(i,now) for i in ids}
        self.empty_since = min(self.clear_windows.values(), default=now)
        if now - self.empty_since >= self.seconds:
            self.reset()
            self.job, self.last, self.confirmed = job, now, True
            return 'runout'
        return None

    def update(self, job, zones, now):
        if len(zones) == 1:
            return self.single(job, zones[0], now)
        if not job or job != self.job or (self.last is not None and now - self.last > 3):
            self.reset()
        self.job, self.last = job, now
        if not job:
            return None
        if self.phase and now - self.started > 120:
            self.reset()
            return 'timeout'
        pattern = ''.join({'present': 'P', 'empty': 'E'}.get(z, '?') for z in zones)
        if pattern == 'PPP':
            self.confirmed = False
            self.good += 1
            self.missing = self.phase = self.uncertain = 0
            if self.good >= self.arm_frames:
                self.armed = True
            return None
        self.good = 0
        if not self.armed:
            return None
        if pattern == 'EEE':
            self.missing += 1
            if self.missing >= (3 if self.phase == 2 else 6):
                event = 'runout' if self.phase == 2 else 'lost'
                self.reset()
                self.confirmed = event == 'runout'
                self.job, self.last = job, now
                return event
            return None
        self.missing = 0
        if pattern == 'EPP' and self.phase < 2:
            if not self.phase:
                self.started = now
            self.phase, self.uncertain = 1, 0
        elif pattern == 'EEP' and self.phase:
            self.phase, self.uncertain = 2, 0
        elif (self.phase, pattern) in ((0, '?PP'), (1, 'E?P'), (2, 'EE?')):
            # The tip can partially cover a scan band for several seconds.
            self.uncertain += 1
            if self.uncertain >= 40:
                self.reset()
                return 'uncertain'
        elif pattern in ('PPE', 'PEE', 'EPE', 'PEP') or pattern == 'EPP':
            self.reset()
            return 'direction'
        else:
            self.uncertain += 1
            if self.uncertain >= 4:
                self.reset()
                return 'uncertain'
        return None


def printer(base):
    data = json.loads(request(base + '/printer/objects/query?print_stats&pause_resume'))
    status = data['result']['status']
    stats = status['print_stats']
    return stats['filename'], stats['state'], status['pause_resume']['is_paused'], float(stats['total_duration'])


def pause(base, job, duration):
    name, state, paused, elapsed = printer(base)
    if name != job or state != 'printing' or paused is not False or elapsed < duration:
        return 'Pause skipped: print changed'
    try:
        request(base + '/printer/print/pause', post=True)
    except OSError:
        # A timeout may have occurred after the command arrived. Verify, never resend.
        pass
    for attempt in range(3):
        if attempt:
            time.sleep(0.5)
        try:
            name, state, paused, _ = printer(base)
            if name == job and state == 'paused' and paused is True:
                return 'Pause verified'
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return 'Pause unconfirmed — check printer now'
