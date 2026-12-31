"""Local Klipper extra. No camera processing, HTTP or arbitrary G-code input."""
import json
import logging
import os
from pathlib import Path
import time

NAME = 'StrandWatch'
OBJECT = 'filament_switch_sensor ' + NAME


class Sensor:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')
        self.printer.load_object(config, 'respond')  # Mainsail prompt dismissal
        self.path = Path('/run/user') / str(os.getuid()) / 'strandwatch.json'
        self.setting = Path.home() / '.local/share/strandwatch/sensor-enabled'
        try:
            self.enabled = self.setting.read_text().strip() == '1'
        except FileNotFoundError:
            self.enabled = True
        except OSError:
            self.enabled = False
        self.present = self.allowed = self.armed = False
        self.source = self.job = self.last = None
        self.state = 'offline'
        self.count = 0
        self.alert = ''
        self.sequence = 0
        self.epoch = 0
        self.printer.add_object(OBJECT, self)
        for cmd, handler in [('SET_FILAMENT_SENSOR', self.set_enabled),
                             ('QUERY_FILAMENT_SENSOR', self.query)]:
            self.gcode.register_mux_command(cmd, 'SENSOR', NAME, handler,
                                            desc='StrandWatch virtual filament sensor')
        self.printer.register_event_handler('klippy:ready', self.ready)

    def ready(self):
        # Klipper treats every attribute named stats as a periodic callback.
        self.print_stats = self.printer.lookup_object('print_stats')
        self.sd = self.printer.lookup_object('virtual_sdcard')
        self.pause = self.printer.lookup_object('pause_resume')
        if 'debugoutput' not in self.printer.get_start_args():
            self.reactor.register_timer(self.poll, self.reactor.NOW)

    def disarm(self):
        self.count = 0
        self.armed = False
        self.epoch += 1

    def set_enabled(self, gcmd):
        value = gcmd.get_int('ENABLE', 1, minval=0, maxval=1)
        try:
            self.setting.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.setting.with_suffix('.tmp')
            tmp.write_text(str(value))
            tmp.replace(self.setting)
        except OSError:
            raise gcmd.error('Could not save sensor setting; unchanged')
        self.enabled = bool(value)
        self.disarm()
        self.query(gcmd)

    def query(self, gcmd):
        mode = ('disabled' if not self.enabled else 'monitor only' if not self.allowed
                else 'armed' if self.armed else 'waiting for loaded filament during a print')
        gcmd.respond_info('StrandWatch: %s; %s' % (self.state, mode))

    def get_status(self, eventtime):
        # Mainsail only knows Detected/Empty. Keep the last known reading
        # through faults; expose freshness and the actual state separately.
        return dict(enabled=self.enabled, filament_detected=self.present,
                    state=self.state, armed=self.armed, pause_allowed=self.allowed,
                    alert=self.alert, sequence=self.sequence)

    def active_job(self):
        if (self.printer.is_shutdown() or not self.sd.is_active()
                or self.print_stats.state != 'printing' or self.pause.is_paused
                or self.pause.pause_command_sent or self.print_stats.print_start_time is None):
            return None
        return (self.print_stats.filename, self.print_stats.print_start_time,
                self.print_stats.prev_pause_duration)

    def notice(self, message, popup=False):
        self.alert = message
        self.sequence += 1
        self.gcode.respond_info('StrandWatch: ' + message)
        if popup:
            for line in ('begin StrandWatch', 'text ' + message, 'show'):
                self.gcode.respond_info('action:prompt_' + line)

    def fault(self, reason):
        changed = self.state != reason
        self.disarm()
        self.state, self.last, self.allowed = reason, None, False
        if changed:
            self.notice(reason + ' - detection disarmed; no pause requested.',
                        bool(self.job and self.enabled))

    def poll(self, eventtime):
        if self.printer.is_shutdown():
            return self.reactor.NEVER
        try:
            job = self.active_job()
            if job != self.job:
                self.disarm()
                self.job = job
            try:
                with self.path.open('rb') as f:
                    data = json.loads(f.read(1024))
                self.observe(data, time.monotonic())
            except (OSError, ValueError, KeyError, TypeError, OverflowError):
                self.fault('Sensor feed offline')
        except Exception:
            # A peripheral failure must never bring down the printer.
            logging.exception('StrandWatch sensor error')
            self.disarm()
            self.state, self.allowed = 'Sensor error', False
        return self.reactor.monotonic() + 0.2

    def observe(self, data, now):
        stamp, source, state = data['stamp'], data['source'], data['state']
        if (not 0 <= now-stamp <= 1.5 or not isinstance(source, str) or not source
                or state not in ('present', 'partial', 'empty', 'unknown', 'offline')):
            self.fault('Sensor feed offline')
            return
        if state in ('unknown', 'offline'):
            self.fault('Camera unavailable' if state == 'offline' else 'View unclear')
            return
        if self.source != source or self.last is None or not 0 <= stamp-self.last <= 1.5:
            self.disarm()
            self.last = None
            self.source = source
        if self.last == stamp:
            return
        self.last, self.state = stamp, state
        if self.allowed != (data['allow_pause'] is True):
            self.disarm()
        self.allowed = data['allow_pause'] is True
        if state == 'present':
            self.present = True
        elif state == 'empty':
            self.present = False
        if not self.enabled or not self.job:
            self.disarm()
            return
        if state == 'present':
            self.count += 1
            if self.count >= 3 and data['armed'] is True:
                self.armed = True
            return
        self.count = 0
        if not self.armed:
            return
        if state != 'empty' or data['confirmed'] is not True:
            if data['armed'] is not True:
                self.disarm()
            return
        self.disarm()
        if not self.allowed:
            self.notice('Filament runout - monitor only; would pause.', True)
            return
        # At most once per armed crossing. Recheck the job under the G-code
        # mutex so a queued PAUSE cannot affect a replacement or resumed job.
        job, epoch = self.job, self.epoch
        try:
            with self.gcode.get_mutex():
                if (not self.enabled or self.epoch != epoch or self.active_job() != job
                        or not 0 <= time.monotonic()-stamp <= 1.5):
                    self.notice('Runout - pause skipped; print or reading changed.', True)
                    return
                self.gcode.run_script_from_command('PAUSE')
            verified = self.pause.is_paused and not self.sd.is_active()
        except Exception:
            logging.exception('StrandWatch PAUSE failed')
            verified = False
        self.notice('Filament runout - paused. Reload, then resume manually.' if verified
                    else 'Runout - pause unconfirmed. Check printer now.', True)


def load_config(config):
    return Sensor(config)
