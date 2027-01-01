"""Color changes, lighting, geometry and persisted camera profiles. Synthetic inputs only."""
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageEnhance

from strandwatch import Watch, adjusted, config_id, tuning
from vision import analyze, exposure, learn_box, learn_regions


BOX = [85, 48, 235, 192]
ZONES = [[85, 20, 235, 104], [85, 140, 235, 220]]


def scene(color='black', *, bg=95, shift=0, slope=0, width=10, tip=0):
    im = Image.new('RGB', (320, 240), (bg,)*3)
    if color is not None:
        x = 160+shift
        ImageDraw.Draw(im).line((x+(tip-120)*slope, tip, x+120*slope, 240), color, width)
    return im


class AutoTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(json.dumps(learn_box(scene(), BOX, auto=True)))

    def state(self, image):
        return analyze(image, self.config)['zones'][0]

    def test_one_calibration_many_spools(self):
        saved = config_id(self.config)
        for color in ('white', 'red', 'blue', 'yellow', (30,130,90), 'black'):
            result = analyze(scene(color, shift=17), self.config)
            self.assertEqual(result['zones'], ['present'])
            self.assertEqual(result['quality']['width'], 10)
            self.assertGreaterEqual(result['quality']['separation'], 60)
        self.assertEqual(self.state(scene(None)), 'empty')
        self.assertEqual(self.state(scene('white')), 'present')
        self.assertEqual(config_id(self.config), saved)

    def test_light_to_dark_horizontal_and_moderate_exposure(self):
        def rotated(im):
            return im.transpose(Image.Transpose.TRANSPOSE)
        self.config = learn_box(rotated(scene('white', slope=.3)), [48,85,192,235], auto=True)
        for color in ('black','white'):
            for level in (.76,1.2):
                im = ImageEnhance.Brightness(rotated(scene(color, slope=.3))).enhance(level)
                self.assertEqual(self.state(im), 'present')
        self.assertEqual(self.state(rotated(scene(None))), 'empty')

    def test_background_match_too_close_never_arms(self):
        for gray in (83,89,99,110,116):
            im = scene((gray,)*3, slope=.1)
            self.assertEqual(self.state(im), 'unknown')
            with self.assertRaises(ValueError):
                learn_box(im, BOX, auto=True)
        for bg in (0, 50, 130, 255):
            self.assertEqual(self.state(scene(None,bg=bg)), 'unknown')
        # White-on-bright is ambiguous even after successful black calibration.
        cfg = learn_box(scene(bg=227), BOX, auto=True)
        self.assertEqual(analyze(scene((240,)*3,bg=227), cfg)['zones'], ['unknown'])

    def test_sideways_motion_or_changed_shape_is_not_absence(self):
        for kw in (dict(width=29),dict(slope=.4),dict(shift=105),dict(shift=-105)):
            self.assertEqual(self.state(scene('white',**kw)), 'unknown')
        two = scene('white')
        ImageDraw.Draw(two).line((125,0,125,240),'blue',8)
        self.assertEqual(self.state(two),'unknown')
        self.assertEqual(self.state(scene('white',tip=120)),'partial')

    def test_weak_stripe_in_noisy_image(self):
        im = scene((104,)*3)
        for y in range(im.height):
            for x in range(85,235):
                v = im.getpixel((x,y))[0] + ((x+y*3)%5)-2
                im.putpixel((x,y),(v,)*3)
        self.assertEqual(self.state(im),'unknown')

    def test_color_change_and_tip_across_zones(self):
        for rule in ('any','all'):
            cfg = learn_regions(scene(), ZONES, rule, auto=True)
            self.assertEqual(analyze(scene('white'),cfg)['vote'],'present')
            passed = analyze(scene('white',tip=120),cfg)
            self.assertEqual(passed['zones'],['empty','present'])
            self.assertEqual(passed['vote'],'empty' if rule=='any' else 'partial')
            self.assertEqual(analyze(scene((106,)*3,tip=120),cfg)['vote'],'unknown')
            empty = analyze(scene(None),cfg)
            self.assertEqual(empty['vote'],'empty')
            self.assertEqual(empty['quality']['label'],'No strand')
            self.assertIsNone(empty['quality']['width'])

    def test_saved_preference_manual_compatibility_and_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            args = ('monitor','',{'cam':('Camera',None)},Path(d))
            w = Watch(*args)
            w.sample(scene(),0)
            setup = dict(detector='single',region=BOX,frame=1)
            w.change('calibrate',setup)
            old = w.status()['calibration_id']
            self.assertNotIn('auto',Watch(*args).tuning)
            w.change('calibrate',dict(setup,tuning=dict(auto=True,brightness=80)))
            auto = Watch(*args)
            self.assertNotEqual(auto.status()['calibration_id'],old)
            self.assertTrue(auto.tuning['auto'])
            self.assertEqual(auto.tuning['brightness'],80)
            auto.sample(scene('white'),.5)
            self.assertEqual(auto.status()['result']['zones'],['present'])
            original = auto.path.read_bytes()
            with self.assertRaises(ValueError):
                auto.change('calibrate',dict(setup,detector='directional'))
            self.assertEqual(auto.path.read_bytes(),original)
            for value in (1,0,'true',None,{}):
                with self.assertRaises(ValueError):
                    tuning({'auto':value})

    def test_preview_ignores_manual_values_and_preserves_image(self):
        for bg in (35,95,210):
            image = scene('white',bg=bg)
            original = image.tobytes()
            preview,brightness,contrast = exposure(image)
            self.assertTrue(80 <= brightness <= 125 and 100 <= contrast <= 140)
            self.assertEqual(image.tobytes(),original)
            self.assertEqual(preview, adjusted(image,tuning(dict(auto=True,brightness=60,contrast=140))))
            self.assertNotEqual(preview,image)
