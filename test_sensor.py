from contextlib import nullcontext
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from klipper.strandwatch_sensor import Sensor, OBJECT
from strandwatch import Watch
from test_vision import frame
from vision import learn_box, learn_regions


class NativeTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        home = Path(d.name)
        self.config = MagicMock()
        self.printer = self.config.get_printer.return_value
        self.printer.is_shutdown.return_value = False
        self.printer.get_start_args.return_value = {}
        self.obj = {name: MagicMock() for name in ['gcode','pause_resume','print_stats','virtual_sdcard']}
        self.printer.lookup_object.side_effect = self.obj.__getitem__
        self.pause = self.obj['pause_resume']
        self.pause.is_paused = self.pause.pause_command_sent = False
        self.stats = self.obj['print_stats']
        self.stats.state, self.stats.filename = 'printing', 'part.gcode'
        self.stats.print_start_time, self.stats.prev_pause_duration = 5, 0
        self.sd = self.obj['virtual_sdcard']
        self.sd.is_active.return_value = True
        self.gcode = self.obj['gcode']
        self.gcode.get_mutex.side_effect = nullcontext
        self.commands = []
        def execute(script):
            self.commands.append(script)
            self.pause.is_paused = True
            self.sd.is_active.return_value = False
        self.gcode.run_script_from_command.side_effect = execute
        for p in [patch.object(Path,'home',return_value=home),
                  patch('klipper.strandwatch_sensor.time.monotonic',side_effect=lambda: self.now)]:
            p.start()
            self.addCleanup(p.stop)
        self.now = 100
        self.sensor = Sensor(self.config)
        self.sensor.path = home/'status.json'
        self.sensor.ready()
        (home/'cam.json').write_text(json.dumps(learn_box(frame(), [95,60,225,180])))
        self.watch = Watch('sensor', '', {'cam': ('Camera', None)}, home)
        self.watch.sensor_path = self.sensor.path
        self.watch.sensor_pause = True

    def feed(self, count=1, **kw):
        for _ in range(count):
            self.now += .5
            im = frame(**kw)
            im.putpixel((0,0), (int(2*self.now)%255,0,0))
            self.assertIsNone(self.watch.sample(im, self.now))
            self.watch.publish()
            self.sensor.poll(0)

    def test_klipper_statistics_callback_contract(self):
        # PrinterStats.handle_ready collects attributes by name, including aliases.
        for obj in (self.sensor, self.printer.add_object.call_args.args[1]):
            if hasattr(obj, 'stats'):
                self.assertTrue(callable(obj.stats))
                active, text = obj.stats(0)
                self.assertIsInstance(text, str)

    def test_native_any_stops_at_first_clear_zone(self):
        self.watch.config = learn_regions(frame(),[[90,25,225,100],[95,142,228,215]],'any')
        self.feed(4)
        self.feed(6,tip=120)
        self.assertEqual(self.commands,[])
        self.feed(1,tip=120)
        self.assertEqual(self.watch.result['zones'],['empty','present'])
        self.assertEqual(self.commands,['PAUSE'])
        self.feed(10,tip=240)
        self.feed(4)
        self.assertEqual(self.commands,['PAUSE'])

    def test_native_all_waits_for_last_zone(self):
        self.watch.config = learn_regions(frame(),[[90,25,225,100],[95,142,228,215]],'all')
        self.feed(4)
        self.feed(10,tip=120)
        self.feed(6,tip=240)
        self.assertEqual(self.commands,[])
        self.feed(1,tip=240)
        self.assertEqual(self.commands,['PAUSE'])

    def test_autovision_spool_change_uncertainty_and_rearm(self):
        self.watch.config = learn_box(frame(), [95,60,225,180], auto=True)
        self.feed(4)
        self.feed(5,color='white')
        self.assertTrue(self.sensor.armed)
        self.feed(2,color=(198,208,218))
        self.assertFalse(self.sensor.armed)
        self.feed(9,tip=240)
        self.assertEqual(self.commands,[])
        self.feed(4,color='white')
        self.feed(9,tip=240)
        self.assertEqual(self.commands,['PAUSE'])

    def test_native_replay_pause_once_no_resume(self):
        self.printer.add_object.assert_called_once_with(OBJECT, self.sensor)
        self.feed(3)
        self.assertTrue(self.sensor.armed)
        self.feed(6,tip=240)
        self.assertEqual(self.commands, [])
        self.feed(tip=240)
        self.assertIn('paused.', self.sensor.alert)
        self.assertFalse(self.sensor.present)
        self.feed(5,tip=240)
        self.feed(4)
        self.assertTrue(self.sensor.present)
        self.assertEqual(self.commands, ['PAUSE'])

    def test_idle_dry_run_and_resume_need_fresh_presence(self):
        self.stats.state = 'standby'
        self.feed(4)
        self.feed(7,tip=240)
        self.stats.state = 'printing'
        self.feed(3,tip=240)
        self.assertFalse(self.sensor.armed)
        self.watch.sensor_pause = False
        self.feed(4)
        self.feed(7,tip=240)
        self.assertIn('monitor only', self.sensor.alert)
        self.watch.sensor_pause = True
        self.feed(3)
        self.stats.prev_pause_duration += 1
        self.feed(8,tip=240)
        self.assertEqual(self.commands, [])

    def test_switch_persists_and_does_not_inherit_absence(self):
        self.feed(4)
        command = MagicMock()
        command.get_int.return_value = 0
        self.sensor.set_enabled(command)
        self.assertFalse(Sensor(self.config).enabled)
        self.feed(8,tip=240)
        command.get_int.return_value = 1
        self.sensor.set_enabled(command)
        self.assertTrue(Sensor(self.config).enabled)
        self.feed(4,tip=240)
        self.assertEqual(self.commands, [])
        self.feed(3)
        self.feed(7,tip=240)
        self.assertEqual(self.commands, ['PAUSE'])

    def test_job_replaced_during_pause(self):
        def changed():
            self.stats.print_start_time += 12
            return nullcontext()
        self.gcode.get_mutex.side_effect = changed
        self.feed(4)
        self.feed(9,tip=240)
        self.assertIn('skipped', self.sensor.alert)
        self.assertEqual(self.commands, [])

    def test_faults_repeated_stale_blackout_and_missing_feed(self):
        self.feed(1)
        for _ in range(7):
            self.sensor.poll(0)
        self.assertFalse(self.sensor.armed)
        self.feed(3)
        self.now += 2
        self.sensor.poll(0)
        self.assertFalse(self.sensor.armed)
        self.assertTrue(self.sensor.present)
        self.feed(3)
        self.watch.offline('Camera frozen')
        self.watch.publish()
        self.sensor.poll(0)
        self.assertFalse(self.sensor.armed)
        self.assertIn('Camera', self.sensor.alert)
        self.assertTrue(self.sensor.present)
        self.feed(3)
        self.sensor.path.unlink()
        self.sensor.poll(0)
        self.assertFalse(self.sensor.armed)
        self.feed(3)
        self.feed(1,color='red')
        self.assertIn('unclear', self.sensor.alert)
        self.feed(10,tip=240)
        self.assertEqual(self.commands, [])

    def test_starting_empty_and_busy_pause(self):
        self.feed(9,tip=240)
        self.assertFalse(self.sensor.armed)
        self.feed(4)
        self.pause.pause_command_sent = True
        self.feed(9,tip=240)
        self.assertEqual(self.commands, [])
        with self.assertRaises(ValueError):
            self.watch.change('reset', {})
