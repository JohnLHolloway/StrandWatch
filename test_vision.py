import json
import unittest

from PIL import Image, ImageDraw, ImageEnhance

from vision import analyze, calibrate


BG = (192, 202, 212)
INK = (40, 50, 130)


def frame(shift=0, slope=0, tip=0, width=6, color=INK):
    image = Image.new('RGB', (320, 240), BG)
    if tip < image.height:
        x = 160 + shift
        ImageDraw.Draw(image).line((round(x + (tip-120)*slope), tip,
                                    round(x + 120*slope), 240), color, width)
    return image


class VisionTests(unittest.TestCase):
    def test_angle_color_shift_dimming(self):
        reference = frame(slope=-0.55)
        config = json.loads(json.dumps(calibrate(reference, 165, 120), allow_nan=False))
        self.assertEqual(config['size'], [320, 240])
        self.assertEqual(config['color'], list(INK))
        self.assertAlmostEqual(config['width'], 6, delta=1.2)
        x, y, x2, y2 = config['line']
        self.assertLess(y, y2)
        self.assertAlmostEqual((x2-x)/(y2-y), -0.55, delta=0.02)
        moved = ImageEnhance.Brightness(frame(shift=10, slope=-0.55)).enhance(0.65)
        result = analyze(moved, config)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result['zones'], ['present']*3)
        self.assertAlmostEqual(result['line'][0], x+10, delta=1)
        self.assertIsInstance(result['score'], int)
        self.assertEqual(result['score'], 100)

    def test_dimmed_loss_and_new_angle(self):
        config = calibrate(frame(), 160, 120)
        changed = analyze(frame(slope=0.09), config)
        self.assertEqual(changed['zones'], ['present']*3)
        x, y, x2, y2 = changed['line']
        self.assertAlmostEqual((x2-x)/(y2-y), 0.09, delta=0.01)
        dim = ImageEnhance.Brightness(frame(tip=240)).enhance(0.7)
        self.assertEqual(analyze(dim, config)['zones'], ['empty']*3)

    def test_progressive_loss(self):
        config = calibrate(frame(), 160, 120)
        for count in range(4):
            result = analyze(frame(tip=count*80), config)
            self.assertEqual(result['zones'], ['empty']*count + ['present']*(3-count))
            self.assertEqual(result['score'], round(100*(3-count)/3))
        self.assertEqual(analyze(frame(tip=120), config)['zones'],
                         ['empty', 'unknown', 'present'])

    def test_horizontal_and_reverse(self):
        image = frame(slope=0.25).transpose(Image.Transpose.TRANSPOSE)
        partial = frame(slope=0.25, tip=80).transpose(Image.Transpose.TRANSPOSE)
        for reverse in (False, True):
            config = calibrate(image, 120, 160, reverse=reverse)
            self.assertEqual(config['line'][0] > config['line'][2], reverse)
            zones = ['empty', 'present', 'present']
            self.assertEqual(analyze(partial, config)['zones'], zones[::-1] if reverse else zones)

    def test_ambiguity_and_exit(self):
        config = calibrate(frame(), 160, 120)
        double = frame()
        ImageDraw.Draw(double).line((175, 0, 175, 240), INK, 6)
        for image in (double, frame(color='red'), frame(width=20), frame(shift=22),
                      frame(shift=40), Image.new('RGB', (320, 240), 'black')):
            self.assertEqual(analyze(image, config)['zones'], ['unknown']*3)
        self.assertEqual(analyze(frame(slope=0.4), config)['zones'],
                         ['unknown', 'present', 'unknown'])

    def test_region_with_clutter_and_progressive_loss(self):
        scene = Image.new('RGB', (800, 600), 'black')
        box = [250, 90, 570, 330]
        scene.paste(frame(), box)
        config = calibrate(scene, 410, 210, region=box)
        self.assertEqual(config['size'], [800, 600])
        self.assertAlmostEqual(config['line'][0], 410, delta=1)
        for count in range(4):
            scene.paste(frame(tip=count*80), box)
            result = analyze(scene, config)
            self.assertEqual(result['zones'], ['empty']*count + ['present']*(3-count))
        # A strand outside the selected crop should veto an empty verdict.
        scene = Image.new('RGB', (800, 600), BG)
        ImageDraw.Draw(scene).line((190, 0, 190, 599), INK, 6)
        self.assertEqual(analyze(scene, config)['zones'], ['unknown']*3)

    def test_horizontal_region_reversed(self):
        scene = Image.new('RGB', (800, 600), 'black')
        box = [60, 140, 300, 460]
        scene.paste(frame().transpose(Image.Transpose.TRANSPOSE), box)
        config = calibrate(scene, 180, 300, True, box)
        scene.paste(frame(tip=80).transpose(Image.Transpose.TRANSPOSE), box)
        self.assertEqual(analyze(scene, config)['zones'], ['present', 'present', 'empty'])

    def test_reject_invalid_region(self):
        for box in ([-1, 0, 300, 200], [10, 0, 321, 160], [0, 0, 90, 90],
                    [140, 110, 180, 140], [10.1, 0, 250, 180], [1, 2], 'bad'):
            with self.assertRaises(ValueError):
                calibrate(frame(), 160, 120, region=box)

    def test_poor_calibration(self):
        for image in (frame(tip=240), frame(width=1), frame(color=(180, 190, 200)),
                      frame(width=65), frame(shift=60)):
            with self.assertRaises(ValueError):
                calibrate(image, 160, 120)
        with self.assertRaises(ValueError):
            calibrate(frame(), -1, 120)
        with self.assertRaises(ValueError):
            analyze(frame().resize((160, 120)), calibrate(frame(), 160, 120))
