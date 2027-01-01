import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import demo
from strandwatch import SENSOR, Watch, adjusted, tuning, jpeg
from monitor import Guard
from vision import region_vote


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.args = ('sensor','http://localhost',{'test':('Camera',None)},Path(temp.name))
        self.w = Watch(*self.args)
        self.w.sensor_path = Path(temp.name)/'evidence.json'
        self.w.sample(demo.frame(0), 0)
        self.status = {'webhooks':{'state':'ready'},'print_stats':{'state':'standby','filename':''},
                       SENSOR:{'enabled':True, 'pause_allowed':False},
                       'pause_resume':{'is_paused':False},'virtual_sdcard':{'is_active':False},
                       'idle_timeout':{'state':'Idle'}}
        req = patch('strandwatch.request',side_effect=lambda url:json.dumps({'result':{'status':self.status}}))
        self.mock = req.start()
        self.addCleanup(req.stop)
        self.single = dict(detector='single',frame=1,region=[315,75,463,178])
        self.zones = dict(detector='regions',frame=1,regions=[self.single['region'],[338,251,487,376]],rule='all')

    def test_first_run_edit_reset_reboot(self):
        self.assertIsNone(self.w.config)
        self.w.sync_sensor()
        self.assertEqual(self.w.status()['edit_lock'],'')
        self.w.change('calibrate',self.single)
        before=self.w.source
        self.w.change('calibrate',dict(self.single,region=[330,160,469,301]))
        self.assertNotEqual(before,self.w.source)
        self.assertFalse(self.w.guard.armed)
        self.assertEqual(Watch(*self.args).config['region'],[330,160,469,301])
        self.w.change('reset',{})
        self.assertIsNone(Watch(*self.args).config)
        self.w.publish()
        self.assertEqual(json.loads(self.w.sensor_path.read_text())['state'],'offline')

    def test_lock_rechecked_even_after_idle_page(self):
        self.w.change('calibrate',self.single)
        original=self.w.path.read_bytes()
        for obj,field,value in [('print_stats','state','printing'),('print_stats','state','paused'),
                                ('virtual_sdcard','is_active',True),('pause_resume','is_paused',True),
                                ('webhooks','state','shutdown'),('idle_timeout','state','Printing'),
                                (SENSOR,'pause_allowed',True)]:
            old=self.status[obj][field]
            self.w.sync_sensor()
            self.assertFalse(self.w.edit_lock())
            self.status[obj][field]=value
            for action in ('reset','calibrate'):
                with self.assertRaises(ValueError):
                    self.w.change(action,self.zones)
                self.assertTrue(self.w.edit_lock())
            self.status[obj][field]=old
        self.mock.side_effect=OSError()
        with self.assertRaisesRegex(ValueError,'Moonraker'):
            self.w.change('reset',{})
        self.assertEqual(self.w.path.read_bytes(),original)
        self.w.sensor_pause=True
        with self.assertRaisesRegex(ValueError,'Auto-pause'):
            self.w.change('reset',{})

    def test_multizone_monitoring_and_replay(self):
        for rule in ('all','any'):
            self.w.change('calibrate',dict(self.zones,rule=rule))
            self.assertEqual(Watch(*self.args).status()['config']['rule'],rule)
            for i in range(20,85):
                self.assertIsNone(self.w.sample(demo.frame(i),i/2))
                if i==56:
                    self.assertEqual(self.w.result['zones'],['empty','present'])
                    self.assertEqual(self.w.result['vote'],'empty' if rule=='any' else 'partial')
            self.assertTrue(self.w.guard.confirmed)
            self.w.publish()
            self.assertFalse(json.loads(self.w.sensor_path.read_text())['allow_pause'])
        controlled=Watch('pause',*self.args[1:])
        actions=[]
        for i in range(44,68):
            action=controlled.sample(demo.frame(i),i/2,('sample','printing',False,i/2))
            if action:
                actions.append(action)
        self.assertEqual(len(actions),1)
        self.assertEqual(actions[0][0],'sample')

    def test_tuned_confirmation_on_same_zone_not_alternating_gaps(self):
        guard = Guard(4,5)
        for i in range(4):
            guard.single('part','present',i*.5)
        self.assertFalse(guard.armed)
        guard.single('part','present',2)
        self.assertTrue(guard.armed)
        for i in range(12):
            self.assertIsNone(guard.single('part','empty',2.5+i*.5,[i%2]))
        for i in range(8):
            self.assertIsNone(guard.single('part','empty',8.5+i*.5,[0]))
        self.assertEqual(guard.single('part','empty',12.5,[0]),'runout')
        self.assertEqual((guard.arm_frames,guard.seconds),(5,4))

    def test_adjustments_relearn_reload_and_apply_to_detection(self):
        settings=dict(brightness=95,contrast=112,sharpness=150,arm_frames=5,seconds=4)
        self.w.change('calibrate',dict(self.zones,tuning=settings))
        watch=Watch(*self.args)
        self.assertEqual(watch.status()['tuning'],settings)
        for i in range(5):
            watch.sample(demo.frame(i),i*.5)
            self.assertEqual(watch.guard.armed,i==4)
            self.assertEqual(watch.result['zones'],['present','present'])
        self.assertEqual(watch.guard.seconds,4)
        self.assertEqual(watch.frames[5],jpeg(demo.frame(4)))
        self.assertNotEqual(jpeg(adjusted(demo.frame(4),settings)),watch.frames[5])
        self.assertIsNotNone(watch.history[-1])
        for values in [dict(contrast=161),dict(sharpness=-1),dict(seconds=1),dict(seconds=True),
                       dict(arm_frames=2),dict(brightness=0),dict(pause=True),[]]:
            with self.assertRaises(ValueError):
                tuning(values)

    def test_operator_approval_bound_to_calibration_and_revoked_on_edit(self):
        self.w.change('calibrate', self.zones)
        self.w.approval_path.write_text('wrong')
        self.w.refresh_approval()
        self.assertFalse(self.w.sensor_pause)
        self.w.approval_path.write_text(self.w.status()['calibration_id'])
        self.w.refresh_approval()
        self.assertTrue(self.w.sensor_pause)
        self.w.publish()
        self.assertTrue(json.loads(self.w.sensor_path.read_text())['allow_pause'])
        self.status[SENSOR]['pause_allowed']=True
        with self.assertRaisesRegex(ValueError,'Confirm'):
            self.w.change('reset',{})
        with self.assertRaisesRegex(ValueError,'Confirm'):
            self.w.change('calibrate', self.single)
        self.assertTrue(self.w.sensor_pause)
        self.w.change('calibrate',dict(self.single,disarm=True))
        self.assertFalse(self.w.approval_path.exists())
        self.assertFalse(self.w.sensor_pause)
        self.w.publish()
        self.assertFalse(json.loads(self.w.sensor_path.read_text())['allow_pause'])

    def test_invalid_zone_does_not_replace_good_calibration(self):
        self.w.change('calibrate',self.single)
        previous=self.w.path.read_bytes()
        for change in [dict(rule='custom'),dict(regions=[]),dict(regions=[self.single['region']]*2),
                       dict(regions=[self.single['region']]*5),dict(regions=[[0,0,3,4],self.single['region']])]:
            with self.assertRaises(ValueError):
                self.w.change('calibrate',dict(self.zones,**change))
            self.assertEqual(previous,self.w.path.read_bytes())

    def test_ambiguity_blocks_any_and_all(self):
        for rule in ('all','any'):
            for state in ('partial','unknown'):
                self.assertEqual(region_vote(['empty',state],rule),state)
            self.assertEqual(region_vote(['present']*4,rule),'present')
            self.assertEqual(region_vote(['empty']*4,rule),'empty')
