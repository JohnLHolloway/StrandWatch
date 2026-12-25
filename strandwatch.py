import argparse
import io
import json
import time
from urllib.request import Request, urlopen

from PIL import Image, ImageChops, ImageDraw


def request(url, post=False):
    req = Request(url, data=b'' if post else None, headers={'Cache-Control': 'no-cache'})
    with urlopen(req, timeout=3) as response:
        return response.read(8000000)


def snapshot(url):
    raw = request(url)
    with Image.open(io.BytesIO(raw)) as image:
        return image.convert('RGB'), raw


def classify(empty, current, width):
    if empty.size != current.size or not 2 <= width <= empty.width // 5:
        raise ValueError('Check calibration and strand width')
    r, g, b = ImageChops.difference(empty, current).split()
    delta = ImageChops.lighter(ImageChops.lighter(r, g), b)
    present = absent = 0
    # Vote across rows, allowing a curved strand to move within the box.
    for y in range(delta.height):
        row = [delta.getpixel((x, y)) for x in range(delta.width)]
        if max(row) < 16:
            absent += 1
            continue
        run = longest = total = 0
        for value in row:
            if value >= 22:
                total += 1
                run += 1
                longest = max(run, longest)
            else:
                run = 0
        if longest >= max(2, width / 2) and total <= 2 * width:
            present += 1
    if present >= 0.8 * delta.height:
        return 'present'
    if absent >= 0.8 * delta.height:
        return 'empty'
    return 'unknown'


class Guard:
    def __init__(self):
        self.job = None
        self.armed = False
        self.good = self.missing = 0

    def update(self, job, state):
        if not job or job != self.job:
            self.armed = False
            self.good = self.missing = 0
            self.job = job
        if not job:
            return False
        self.good = self.good + 1 if state == 'present' else 0
        if self.good >= 3:
            self.armed = True
        self.missing = self.missing + 1 if state == 'empty' and self.armed else 0
        if self.missing >= 5:
            self.armed = False
            return True
        return False


def printing(base):
    data = json.loads(request(base + '/printer/objects/query?print_stats&pause_resume'))
    status = data['result']['status']
    stats = status['print_stats']
    if stats['state'] == 'printing' and status['pause_resume']['is_paused'] is False:
        return stats['filename']
    return None


def trigger(base, job):
    if not job or printing(base) != job:
        return 'Pause skipped: job changed'
    response = json.loads(request(base + '/printer/print/pause', post=True))
    if response.get('result') != 'ok':
        raise RuntimeError('Pause not acknowledged')
    return 'Pause acknowledged'


def main():
    parser = argparse.ArgumentParser(description='Watch vertical filament against a fixed background')
    parser.add_argument('mode', choices=['preview', 'empty', 'watch'])
    parser.add_argument('--camera', default='http://127.0.0.1/webcam/?action=snapshot')
    parser.add_argument('--box', nargs=4, type=int, metavar=('X', 'Y', 'W', 'H'))
    parser.add_argument('--width', type=int, default=4, help='strand width in pixels')
    parser.add_argument('--pause', action='store_true', help='enable Moonraker pause during watch')
    parser.add_argument('--moonraker', default='http://127.0.0.1:7125')
    args = parser.parse_args()
    if args.mode != 'watch':
        image, _ = snapshot(args.camera)
        if args.box:
            x, y, w, h = args.box
            if min(w, h) < 16 or min(x, y) < 0 or x+w > image.width or y+h > image.height:
                parser.error('Choose an in-frame box at least 16 by 16 pixels')
            box = (x, y, x+w, y+h)
            region = image.crop(box)
            ImageDraw.Draw(image).rectangle((x, y, x+w-1, y+h-1), outline='lime')
        if args.mode == 'empty':
            if not args.box:
                parser.error('empty needs --box X Y W H')
            classify(region, region, args.width)
            region.save('empty.png')
            with open('calibration.json', 'w') as file:
                json.dump(dict(size=image.size, box=box, width=args.width), file)
        image.save('preview.png')
        print('Saved preview.png', image.size)
        return

    with open('calibration.json') as file:
        config = json.load(file)
    empty = Image.open('empty.png').convert('RGB')
    base = args.moonraker.rstrip('/')
    guard = Guard()
    previous = None
    print('AUTO-PAUSE ENABLED' if args.pause else 'MONITOR ONLY', flush=True)
    while True:
        try:
            image, raw = snapshot(args.camera)
            if list(image.size) != config['size']:
                raise ValueError('Resolution changed; recalibrate')
            region = image.crop(config['box'])
            state = classify(empty, region, config['width']) if raw != previous else 'duplicate'
            previous = raw
            job = printing(base) if args.pause else 'simulation'
            fired = guard.update(job, state)
            print(time.strftime('%T'), state, 'armed' if guard.armed else 'waiting', guard.missing, flush=True)
            if fired:
                print('RUNOUT:', trigger(base, job) if args.pause else 'would pause', flush=True)
        except Exception as error:
            guard = Guard()
            print('Disarmed:', type(error).__name__, flush=True)
        time.sleep(0.5)


if __name__ == '__main__':
    main()
