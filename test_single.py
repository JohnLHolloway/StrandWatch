import io
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageEnhance

import demo
from monitor import Guard
from strandwatch import Watch, jpeg
from test_vision import INK, frame
from vision import analyze, learn_box


BOX = [95, 60, 225, 180]


class SingleBoxTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(json.dumps(learn_box(frame(), BOX)))

    def state(self, image):
        return analyze(image, self.config)['zones'][0]

    def test_presence_tip_and_loss(self):
        self.assertEqual(self.state(frame(shift=23)), 'present')
        self.assertEqual(self.state(frame(tip=120)), 'partial')
        self.assertEqual(self.state(frame(tip=240)), 'empty')
        self.assertEqual(self.state(frame(shift=92)), 'unknown')
        self.assertEqual(self.state(frame(color='red')), 'unknown')
        self.assertEqual(self.state(frame(width=31)), 'unknown')

    def test_fixed_spool_edge_does_not_veto_loss_but_sway_still_does(self):
        def scene(**kwargs):
            image = frame(**kwargs)
            ImageDraw.Draw(image).rectangle((270, 0, 277, 239), fill=INK)
            return image
        config = json.loads(json.dumps(learn_box(scene(), BOX)))
        self.assertEqual(analyze(scene(tip=240), config)['zones'], ['empty'])
        self.assertEqual(analyze(scene(shift=87), config)['zones'], ['unknown'])
        self.assertEqual(analyze(scene(shift=-82), config)['zones'], ['unknown'])
        self.assertEqual(analyze(scene(), config)['zones'], ['present'])

    def test_horizontal_and_diagonal(self):
        for angle in (-0.4, 0.4):
            horizontal = frame(slope=angle).transpose(Image.Transpose.TRANSPOSE)
            config = learn_box(horizontal, [60, 95, 180, 225])
            self.assertTrue(config['swap'])
            self.assertEqual(analyze(horizontal, config)['zones'], ['present'])

    def test_bad_box_or_ambiguous_background(self):
        for box in (None, 'X', [0,0,10,60], [-1,0,200,90], [1,2,300,300], [0,0,128,128]):
            with self.assertRaises(ValueError):
                learn_box(frame(), box)
        second = frame()
        ImageDraw.Draw(second).line((180, 0, 180, 239), INK, 6)
        with self.assertRaises(ValueError):
            learn_box(second, BOX)

    def test_dark_washout_and_local_obstruction(self):
        for color in ('black', 'white', (2,2,2), (105,105,105)):
            self.assertEqual(self.state(Image.new('RGB', (320,240), color)), 'unknown')
        region_only = frame()
        ImageDraw.Draw(region_only).rectangle(BOX, fill='black')
        self.assertEqual(self.state(region_only), 'unknown')
        dimmed = ImageEnhance.Brightness(frame(tip=240)).enhance(0.55)
        self.assertEqual(self.state(dimmed), 'unknown')

    def test_three_seconds_not_just_frame_count(self):
        guard = Guard()
        def sample(s, now, job='job'):
            return guard.update(job, [s], now)
        for t in range(3):
            sample('present', t/2)
        self.assertTrue(guard.armed)
        for i in range(30):
            self.assertIsNone(sample('empty', 1.5+i/10))
        self.assertEqual(sample('empty', 4.5), 'runout')
        self.assertIsNone(sample('empty', 5))
        self.assertTrue(guard.confirmed)
        self.assertFalse(guard.armed)

    def test_gaps_and_uncertainty_interrupt_absence(self):
        for interruption in ('unknown', 'partial', 'duplicate', 'present', 'job', 'delay'):
            guard = Guard()
            for i, s in enumerate(['present']*3+['empty']*6):
                guard.update('a', [s], i/2)
            if interruption == 'duplicate':
                guard.interrupt()
            elif interruption == 'job':
                guard.update('b', ['empty'], 4.5)
            elif interruption != 'delay':
                guard.update('a', [interruption], 4.5)
            self.assertIsNone(guard.update('a', ['empty'], 6 if interruption == 'delay' else 5))

    def test_camera_blackout_and_frozen_frame(self):
        watch = Watch('demo','',{'demo':('Demo',None)})
        for t in range(3):
            watch.sample(demo.frame(t), t/2)
        self.assertTrue(watch.guard.armed)
        dark = Image.new('RGB', (800,450), (2,2,2))
        for t in range(2,9):
            watch.sample(dark, t)
        self.assertIn('too dark', watch.message)
        self.assertFalse(watch.guard.armed)
        self.assertIsNone(watch.result)
        for t in range(9,12):
            watch.sample(demo.frame(t), t)
        watch.sample(demo.frame(11), 15)
        self.assertIn('frozen', watch.message)
        self.assertFalse(watch.guard.armed)
        self.assertFalse(any('Runout' in e['message'] for e,_ in watch.events))

    def test_no_click_save_reload_and_jpeg_runout(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = ('monitor','',{'a':('Test',None)},Path(tmp))
            watch = Watch(*args)
            watch.sample(demo.frame(0),0)
            watch.change('calibrate', {'frame':1,'region':[335,170,465,280]})
            watch = Watch(*args)
            self.assertEqual(watch.status()['config']['detector'], 'single')
            for i in range(47,74):
                with Image.open(io.BytesIO(jpeg(demo.frame(i)))) as image:
                    self.assertIsNone(watch.sample(image,i/2))
            self.assertTrue(watch.status()['runout'])
            self.assertEqual(len(watch.events),1)
            self.assertIn('would pause',watch.events[0][0]['message'])
            self.assertIsNone(watch.job)
