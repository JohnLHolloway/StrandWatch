"""Track a straight, opaque filament against a fixed, locally plain backdrop.

Work in scan coordinates (u across the strand, v along the dominant axis).
The obscured background is estimated from its two neighbours, never learned
from subsequent frames. A strand leaving the entire view is indistinguishable
from a missing strand; these measurements alone cannot establish runout.
"""
from collections import Counter
from math import hypot
from statistics import median

from PIL import Image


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


def _outside(pixels, swap, v, u, r, across, width, ref, color, fixed=()):
    # Look beyond the tracking corridor before voting empty. A matching band
    # elsewhere might be the same strand swaying sideways, not a passing tip.
    margin = round(width*2)
    for start, stop in ((0, u-r+margin), (u+r-margin, across)):
        row = _row(pixels, swap, v, start, stop)
        for a, b in _runs(row, ref, 18 if color is None else 40):
            if 0.6*width <= b-a <= 1.7*width and (color is None or _distance(_rgb(row[a:b]), color) < 55):
                # Only a NEW strand-like band is evidence of lateral motion.
                # Spool edges can flicker across the run-width threshold.
                mid = start + (a+b)//2
                if not any(lo <= mid < hi for lo, hi in fixed):
                    return True
    return False


def _fixed_edges(pixels, swap, v, start, stop, across, ref, color):
    """Keep intervals, not images, of existing off-box lookalikes."""
    fixed = []
    for origin, end in ((0, start), (stop, across)):
        row = _row(pixels, swap, v, origin, end)
        for a, b in _runs(row, ref, 18 if color is None else 32):
            if b-a >= 2 and (color is None or _distance(_rgb(row[a:b]), color) < 55):
                fixed.append([origin+a, origin+b])
    return fixed


def learn_box(image, region, *, auto=False):
    """Learn a single crossing without a seed click or an empty reference."""
    if (not isinstance(region, list) or len(region) != 4 or
            any(type(i) is not int for i in region)):
        raise ValueError('Draw a box around one loaded strand')
    left, top, right, bottom = region
    if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError('Keep the box inside the frame')
    if min(right-left, bottom-top) < 48:
        raise ValueError('Draw a larger box (minimum 48 pixels per side)')
    pixels = image.load()
    candidates = []
    for swap in (False, True):
        u0, v0, u1, v1 = (top, left, bottom, right) if swap else region
        samples, centers, widths, colors = [], [], [], []
        for i in range(13):
            v = v0 + (v1-v0)* (i+2)//17
            row = _row(pixels, swap, v, u0, u1)
            bg = _rgb(row)
            threshold = max(16, .43 * max(_distance(c,bg) for c in row)) if auto else 32
            runs = [(a,b) for a,b in _runs(row, bg, threshold) if b-a >= 2]
            if len(runs) != 1:
                break
            a, b = runs[0]
            width = b-a
            if width < 3 or min(a, len(row)-b) < width or width > len(row)/4:
                break
            color = _rgb(row[a+width//4:b-width//4])
            if _distance(bg, color) < (32 if auto else 48) or max(bg) < 22 or min(bg) > 247:
                break
            centers.append((v, u0+(a+b-1)/2))
            samples.append([v, bg])
            widths.append(width)
            colors.append(color)
        if len(samples) != 13:
            continue
        slope, intercept = _fit(centers)
        width = median(widths)
        if (abs(slope) > 1.1 or any(abs(u-slope*v-intercept) > max(3, width)
                                   for v, u in centers)):
            continue
        config = dict(detector='single', region=region, size=list(image.size), swap=swap,
                      samples=samples, color=_rgb(colors), band=width,
                      width=width/hypot(1,slope), line=_line(swap,v0,v1-1,slope,intercept))
        if auto or _single(image, config)['zones'] == ['present']:
            across = image.height if swap else image.width
            config['fixed_edges'] = [_fixed_edges(pixels, swap, v, u0, u1, across, bg,
                                                  None if auto else config['color']) for v, bg in samples]
            if auto:
                config['auto'] = True
                if analyze(image, config)['zones'] != ['present']:
                    continue
            candidates.append((abs(slope), config))
    if not candidates:
        raise ValueError('Box one clear strand with plain, well-lit space on both sides. Avoid hardware and shadows.')
    return min(candidates, key=lambda item: item[0])[1]


def _single(image, config):
    """One presence verdict. Mixed matching and clear rows can be a passing tip."""
    swap, width = config['swap'], config['band']
    l, t, r, b = config['region']
    start, stop, across = (t, b, image.height) if swap else (l, r, image.width)
    pixels = image.load()
    matches = clear = 0
    fixed = config.get('fixed_edges')
    for index, (v, ref) in enumerate(config['samples']):
        row = _row(pixels, swap, v, start, stop)
        bg = _rgb(row)
        gain = (sum(bg)+30)/(sum(ref)+30)
        # Empty needs a close match to the visible background, not just lack of a strand.
        if max(bg) < 20 or min(bg) > 247 or not 0.7 <= gain <= 1.35:
            continue
        offset = _measure(row, ref, config['color'], width)
        if offset == '?':
            continue
        if offset is not None:
            matches += 1
        elif _distance(bg, ref) <= 18:
            target = [gain*c for c in config['color']]
            if not _outside(pixels, swap, v, (start+stop)//2, (stop-start)//2,
                            across, width, bg, target, fixed[index] if fixed else ()):
                clear += 1
    # Do not count one uncertain row as evidence of an empty box.
    if clear == len(config['samples']):
        state = 'empty'
    elif matches >= 11:
        state = 'present'
    elif matches and matches + clear >= 12:
        state = 'partial'
    else:
        state = 'unknown'
    return dict(zones=[state], score=round(100*matches/len(config['samples'])))


def learn_regions(image, regions, rule, *, auto=False):
    if not isinstance(regions, list) or not 2 <= len(regions) <= 4 or rule not in ('all', 'any'):
        raise ValueError('Choose a rule and draw two to four zones')
    boxes = []
    for i, region in enumerate(regions):
        try:
            box = learn_box(image, region, auto=auto)
        except ValueError as exc:
            raise ValueError(f'Zone {i+1}: {exc}') from exc
        l,t,r,b = region
        if any(l < x2 and x1 < r and t < y2 and y1 < b for x1,y1,x2,y2 in regions[:i]):
            raise ValueError('Draw separate zones without overlap')
        boxes.append(box)
    return dict(detector='regions', size=list(image.size), boxes=boxes, rule=rule,
                **({'auto': True} if auto else {}),
                line=boxes[0]['line'], width=boxes[0]['width'],
                region=[fn(row[i] for row in regions) for i,fn in enumerate((min,min,max,max))])


def region_vote(states, rule):
    if 'unknown' in states:
        return 'unknown'
    if 'partial' in states:
        return 'partial'
    if all(z == 'present' for z in states):
        return 'present'
    if all(z == 'empty' for z in states) or rule == 'any' and 'empty' in states:
        return 'empty'
    return 'partial'


def exposure(image):
    # Sample the scene, not just the filament. Preserve headroom and avoid
    # clipping away weak edges with a smooth roll-off at both ends.
    sample = sorted(image.convert('L').resize((64, 36), Image.Resampling.BOX).tobytes())
    mid = sample[len(sample)//2]
    spread = sample[-116] - sample[115]
    brightness = min(125, max(80, round(100 * (128 + 0.5*(mid-128)) / max(1, mid))))
    contrast = 100 + max(0, round((160-spread) / 4))
    pivot = max(1, min(254, mid))
    center = max(1, min(254, pivot * brightness/100))
    def curve(x):
        distance = abs(x-pivot)
        span, room = (pivot, center) if x < pivot else (255-pivot, 255-center)
        gain = contrast/100
        # Monotone rational curve: same slope on either side of the pivot.
        delta = gain*distance / (1 + (gain*span/room - 1)*distance/span)
        return round(center + (-delta if x < pivot else delta))
    return image.point([curve(i) for i in range(256)] * 3), brightness, contrast


def _weak_offsets(row, width, center, bg):
    # Veto very faint bands that a presence threshold would erase. Compare
    # the central half-width with both flanks, including chromatic changes.
    half = max(1, round(width/4))
    for x in range(width, len(row)-width+1, half):
        core = _rgb(row[x-half:x+half])
        side = min(2*half, width//2)
        left = _rgb(row[x-width:x-width+side])
        right = _rgb(row[x+width-side:x+width])
        for channel, (l,c,r) in enumerate(zip(left,core,right)):
            if (c-l >= 3 and c-r >= 3) or (l-c >= 3 and r-c >= 3):
                # A real band repeats in the same channel and polarity at a
                # consistent offset, unlike isolated compression artifacts.
                offset = round((x-center)/half)
                yield channel, c > l, offset
                yield channel, c > l, offset+1
                # A stronger faint band may have moved or changed angle.
                if min(abs(c-l), abs(c-r), abs(c-bg[channel])) >= 6:
                    yield channel, c > l, None


def _band(row, bg, width):
    # Find both edges at a fraction of the actual peak, irrespective of hue
    # or polarity. Require a quiet background on both sides of the band.
    peak = max(_distance(p, bg) for p in row)
    if peak < 29:
        return None
    runs = [(a,b) for a,b in _runs(row, bg, max(15, peak*.43)) if b-a >= 2]
    if len(runs) != 1:
        return None
    a,b = runs[0]
    if min(a,len(row)-b) < width or not .62*width <= b-a <= 1.50*width:
        return None
    quarter = (b-a)//4
    if _distance(_rgb(row[a+quarter:b-quarter]), bg) < 29:
        return None
    return a,b


def _auto_measure(image, adjusted, config):
    """Raw pixels independently veto absence, even if the preview looks blank."""
    swap, width = config['swap'], config['band']
    l,t,r,b = config['region']
    start, stop, across = (t,b,image.height) if swap else (l,r,image.width)
    pixels, enhanced = image.load(), adjusted.load()
    hits, widths, separations, clear = [], [], [], 0
    x,y,x2,y2 = config['line']
    expected = (y2-y)/(x2-x) if swap else (x2-x)/(y2-y)
    faint = Counter()
    for i,(v,ref) in enumerate(config['samples']):
        raw = _row(pixels,swap,v,start,stop)
        bg = _rgb(raw)
        gain = (sum(bg)+30)/(sum(ref)+30)
        if (max(bg) < 22 or min(bg) > 242 or not .65 <= gain <= 1.42 or
                _distance(bg,[gain*c for c in ref]) > 18):
            continue
        row = _row(enhanced,swap,v,start,stop)
        band = _band(row,_rgb(row),width)
        if band is not None:
            a,end = band
            q = (end-a)//4
            diff = _distance(_rgb(raw[a+q:end-q]),bg)
            if diff >= 24:
                hits.append((v,start+(a+end-1)/2))
                widths.append(end-a)
                separations.append(diff)
            continue
        # Empty is a much stronger claim than failing to recognize a strand.
        if _distance(bg,ref) > 18 or max(_distance(c,bg) for c in raw) > 15:
            continue
        center = (y+expected*(v-x) if swap else x+expected*(v-y)) - start
        # A flat scene with a small but distinct stripe is not blank.
        if raw.count(tuple(bg)) >= .65*len(raw) and any(
                end-a >= 2 for a,end in _runs(raw, bg, 1)):
            continue
        faint.update(set(_weak_offsets(raw,width,center,bg)))
        if not _outside(pixels,swap,v,(start+stop)//2,(stop-start)//2,across,width,
                        bg,None,config['fixed_edges'][i]):
            clear += 1
    n = len(hits)
    state, measured, separation = 'unknown', None, None
    if n >= 11:
        slope, intercept = _fit(hits)
        if abs(slope-expected) <= .20 and all(abs(slope*v+intercept-u) <= max(2,width*.35) for v,u in hits):
            state = 'present'
            measured = round(median(widths)/hypot(1,slope),1)
            separation = round(median(separations))
    elif n and n+clear >= 12:
        state = 'partial'
    elif clear == len(config['samples']) and max(faint.values(),default=0) < 8:
        state = 'empty'
    return state, round(100*n/len(config['samples'])) if state != 'unknown' else 0, separation, measured


def evaluate_auto(image, config):
    adjusted, brightness, contrast = exposure(image)
    boxes = config.get('boxes', [config])
    votes = [_auto_measure(image,adjusted,box) for box in boxes]
    zones = [v[0] for v in votes]
    result = dict(zones=zones,score=round(sum(v[1] for v in votes)/len(votes)))
    if len(votes)>1:
        result['vote'] = region_vote(zones,config['rule'])
    separation = width = None
    if all(z == 'present' for z in zones):
        separation = min(v[2] for v in votes)
        width = round(median(v[3] for v in votes),1)
        label = 'Excellent' if separation >= 80 else 'Good' if separation >= 45 else 'Limited'
    else:
        label = 'No strand' if all(z == 'empty' for z in zones) else 'Uncertain'
    result['quality'] = dict(label=label,separation=separation,width=width,
                             brightness=brightness,contrast=contrast)
    return adjusted, result


def analyze(image, config):
    """Report one presence vote or legacy directional zones in full-frame coordinates."""
    if image.mode != 'RGB' or list(image.size) != config['size']:
        raise ValueError('Image format or resolution changed; recalibrate')
    if config.get('auto'):
        return evaluate_auto(image, config)[1]
    if config.get('detector') == 'regions':
        votes = [_single(image, box) for box in config['boxes']]
        states = [v['zones'][0] for v in votes]
        return dict(zones=states, vote=region_vote(states, config['rule']),
                    score=round(sum(v['score'] for v in votes)/len(votes)))
    if config.get('detector') == 'single':
        return _single(image, config)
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
