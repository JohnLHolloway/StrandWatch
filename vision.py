"""Track a straight, opaque filament against a fixed, locally plain backdrop.

Work in scan coordinates (u across the strand, v along the dominant axis).
The obscured background is estimated from its two neighbours, never learned
from subsequent frames. A strand leaving the entire view is indistinguishable
from a missing strand; these measurements alone cannot establish runout.
"""
from math import hypot
from statistics import median


def _rgb(values):
    return [round(median(channel)) for channel in zip(*values)]


def _distance(a, b):
    return max(abs(a[0]-b[0]), abs(a[1]-b[1]), abs(a[2]-b[2]))


def _row(pixels, swap, v, start, stop):
    if swap:
        return [pixels[v, u] for u in range(start, stop)]
    return [pixels[u, v] for u in range(start, stop)]


def _runs(row, bg, threshold):
    start = None
    for i, pixel in enumerate(row):
        if _distance(pixel, bg) >= threshold:
            if start is None:
                start = i
        elif start is not None:
            yield start, i
            start = None
    if start is not None:
        yield start, len(row)


def _fit(points):
    # Least squares fit u = slope * v + intercept.
    x = sum(v for v, u in points) / len(points)
    y = sum(u for v, u in points) / len(points)
    slope = sum((v-x)*(u-y) for v, u in points) / sum((v-x)**2 for v, u in points)
    return slope, y - slope*x


def _trace(image, u, v, swap):
    pixels = image.load()
    across, along = image.size[::-1] if swap else image.size
    radius = min(100, across // 3)
    if radius < 12 or along < 48:
        return None

    def find(center, pos, tolerance):
        start = max(0, round(center)-radius)
        row = _row(pixels, swap, pos, start, min(across, round(center)+radius+1))
        bg = _rgb(row)
        candidates = []
        for a, b in _runs(row, bg, 32):
            mid = start + (a+b-1)/2
            if (2 <= b-a <= radius/2 and min(a, len(row)-b) >= b-a
                    and abs(mid-center) <= tolerance + (b-a)/2):
                candidates.append((mid, b-a))
        return min(candidates, key=lambda p: abs(p[0]-center), default=None)

    seed = find(u, v, min(12, radius/3))
    if seed is None:
        return None
    points = [(v, seed[0])]
    widths = [seed[1]]
    step = max(1, along//120)
    for direction in (-1, 1):
        last = seed[0]
        for pos in range(v+direction*step, along if direction > 0 else -1, direction*step):
            found = find(last, pos, step+1)
            if found is None or not 0.55*seed[1] <= found[1] <= 1.7*seed[1]:
                break
            last, width = found
            points.append((pos, last))
            widths.append(width)
    first, end = min(points)[0], max(points)[0]
    width = median(widths)
    if end-first < max(40, 7*width, along*0.35):
        return None
    slope, intercept = _fit(points)
    if abs(slope) > 1.02 or max(abs(u-slope*v-intercept) for v, u in points) > max(2, width/2):
        return None
    return end-first, slope, intercept, width, first, end, swap


def _line(swap, first, end, slope, intercept):
    def point(v):
        u = slope*v + intercept
        return [v, u] if swap else [u, v]
    return point(first) + point(end)


def calibrate(image, x, y, reverse=False, region=None):
    """Fit within an optional [left, top, right, bottom) box, then use frame coordinates."""
    if region is not None:
        if (not isinstance(region, list) or len(region) != 4
                or any(type(i) is not int for i in region)):
            raise ValueError('Invalid detection box')
        left, top, right, bottom = region
        if not (0 <= left <= x < right <= image.width and 0 <= top <= y < bottom <= image.height):
            raise ValueError('Choose a point inside the detection box')
        if min(right-left, bottom-top) < 48:
            raise ValueError('Draw a larger box (minimum 48 pixels per side)')
        config = calibrate(image.crop(region), x-left, y-top, reverse)
        config.update(region=region, size=list(image.size))
        config['line'] = [a+b for a, b in zip(config['line'], [left, top]*2)]
        # Sampling stays inside the box, but keep the full-frame sideways-exit veto.
        du, dv = (top, left) if config['swap'] else (left, top)
        for sample in config['samples']:
            sample[0] += dv
            sample[1] += du
        return config
    if image.mode != 'RGB' or not (0 <= x < image.width and 0 <= y < image.height):
        raise ValueError('Choose a point inside the RGB image')
    traces = [_trace(image, int(x), int(y), False), _trace(image, int(y), int(x), True)]
    trace = max(filter(None, traces), default=None)
    if not trace:
        raise ValueError('Click nearer a long, straight, contrasting strand')
    span, slope, intercept, width, first, end, swap = trace
    thickness = width / hypot(1, slope)
    if thickness < 2.5:
        raise ValueError('Move closer: aim for at least 3 pixels across the strand')
    if reverse:
        first, end = end, first
    across = image.height if swap else image.width
    radius = max(18, round(4*width), min(90, across//14))
    pixels = image.load()
    samples, colors = [], []
    # Nine independent cross sections per zone, with gaps for the retreating tip.
    for fraction in (1/6, 1/2, 5/6):
        for i in range(-4, 5):
            v = round(first + (end-first)*(fraction + i/60))
            u = round(slope*v + intercept)
            r = min(radius, u, across-1-u)
            if r < 2.5*width:
                raise ValueError('Leave more clear space on both sides of the strand')
            row = _row(pixels, swap, v, u-r, u+r+1)
            margin = round(width*0.85)
            sides = row[:r-margin] + row[r+margin+1:]
            bg = _rgb(sides)
            if sum(_distance(c, bg) > 23 for c in sides) > len(sides)*0.06:
                raise ValueError('Choose a plainer, stationary background')
            core = int(width*0.3)
            colors.append(_rgb(row[r-core:r+core+1]))
            samples.append([v, u, r, bg])
    color = _rgb(colors)
    if any(_distance(color, bg) < 48 for _, _, _, bg in samples) or any(
            _distance(c, color) > 45 for c in colors):
        raise ValueError('Use a more consistent, higher-contrast strand and background')
    config = dict(size=list(image.size), line=_line(swap, first, end, slope, intercept),
                  width=thickness, color=color, swap=swap, band=width, samples=samples)
    if analyze(image, config)['zones'] != ['present']*3:
        raise ValueError('Ambiguous strand: improve contrast or clear the background')
    return config


def _measure(row, ref, color, width):
    """Return center offset for a match, None for clear, or '?' for uncertain."""
    bg = _rgb(row)
    # Allow moderate additive light shifts or a common exposure multiplier.
    gain = (sum(bg)+30)/(sum(ref)+30)
    scaled = [gain*c for c in ref]
    if _distance(bg, ref) > 30 and not (0.48 <= gain <= 1.6 and _distance(scaled, bg) < 20):
        return '?'
    # A blank clipped image can also be a covered or failed camera.
    if (max(bg) < 8 or min(bg) > 247) and _distance(bg, ref) >= 12:
        return '?'
    predicted = [gain*c for c in color]
    shifted = [c+b-a for c, a, b in zip(color, ref, bg)]
    contrast = _distance(bg, predicted)
    if contrast < 30:
        return '?'
    threshold = min(40, max(18, contrast*0.32))
    runs = [(a, b) for a, b in _runs(row, bg, threshold) if b-a >= 2]
    if not runs:
        return None if max(_distance(c, bg) for c in row) < threshold else '?'
    if len(runs) != 1:
        return '?'
    a, b = runs[0]
    if min(a, len(row)-b) < width or not 0.6*width <= b-a <= 1.65*width:
        return '?'
    observed = _rgb(row[a:b])
    error = min(_distance(observed, target) for target in (predicted, shifted, color))
    if error > min(58, contrast*0.5):
        return '?'
    return (a+b-len(row))/2


def _outside(pixels, swap, v, u, r, across, width, ref, color):
    # Look beyond the tracking corridor before voting empty. A matching band
    # elsewhere might be the same strand swaying sideways, not a passing tip.
    margin = round(width*2)
    for start, stop in ((0, u-r+margin), (u+r-margin, across)):
        row = _row(pixels, swap, v, start, stop)
        for a, b in _runs(row, ref, 40):
            if 0.6*width <= b-a <= 1.7*width and _distance(_rgb(row[a:b]), color) < 55:
                return True
    return False


def analyze(image, config):
    """Return three ordered votes, percent matching scans and the current line."""
    if image.mode != 'RGB' or list(image.size) != config['size']:
        raise ValueError('Image format or resolution changed; recalibrate')
    pixels, swap, width = image.load(), config['swap'], config['band']
    samples = config['samples']
    across = image.height if swap else image.width
    zones, points, matches = [], [], []
    for start in (0, 9, 18):
        hits, clear = [], 0
        for v, u, r, bg in samples[start:start+9]:
            row = _row(pixels, swap, v, u-r, u+r+1)
            offset = _measure(row, bg, config['color'], width)
            if offset is None:
                actual = _rgb(row)
                gain = (sum(actual)+30)/(sum(bg)+30)
                target = [gain*c for c in config['color']]
                if not _outside(pixels, swap, v, u, r, across, width, actual, target):
                    clear += 1
            elif offset != '?':
                hits.append((v, u+offset))
        matches.append(len(hits))
        if len(hits) >= 7:
            zones.append('present')
            points.extend(hits)
        elif clear >= 8 and not hits:
            zones.append('empty')
        else:
            zones.append('unknown')
    line = config['line']
    if points:
        slope, intercept = _fit(points)
        first, end = line[::2] if swap else line[1::2]
        # A slant taking the strand out of the search corridor is not a tip.
        for index, (v, u, r, _) in enumerate(samples):
            if abs(slope*v + intercept-u) > r-width:
                zones[index//9] = 'unknown'
        line = _line(swap, first, end, slope, intercept)
    matched = sum(count for count, zone in zip(matches, zones) if zone == 'present')
    return dict(zones=zones, score=round(100*matched/27), line=line)
