"""Local operator approval. No HTTP control endpoints, restarts or G-code."""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from monitor import request
from strandwatch import HOME, config_id, sensor_status


def status():
    data = json.loads(request('http://127.0.0.1:8787/api/status'))
    if data['mode'] != 'sensor' or not re.fullmatch('[0-9a-f]{16}', data['camera']):
        raise ValueError('Use the local --sensor service with one camera first.')
    return data


def check(data, base, directory=HOME):
    sensor, job, lock = sensor_status(base)
    if job or lock or data['edit_lock']:
        raise ValueError(lock or data['edit_lock'] or 'Printer is busy.')
    if not sensor or not sensor['enabled'] or sensor['state'] != 'present':
        raise ValueError('Enable StrandWatch in Mainsail and verify loaded filament.')
    cfg = data['config'] or {}
    if cfg.get('detector') not in ('single','regions'):
        raise ValueError('Draw one or more boxes and test them before enabling protection.')
    if (not data['connected'] or not data['armed'] or not data['result'] or
            data['result']['zones'] != ['present'] * len(cfg.get('regions',[None]))):
        raise ValueError('Wait for stable loaded readings in every zone.')
    saved = json.loads((directory/(data['camera']+'.json')).read_text())
    if config_id(saved) != data['calibration_id']:
        raise ValueError('Calibration differs from the active service. Check the installation.')
    return data['calibration_id']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('status','enable','disable'))
    parser.add_argument('--moonraker',default='http://127.0.0.1:7125')
    args = parser.parse_args()
    os.umask(0o077)
    data = status()
    key = HOME/(data['camera']+'.approved')
    if args.action == 'status':
        print('Auto-pause configured:' if data['sensor_pause'] else 'Monitor only:',data['message'])
        print('Klipper:',data.get('sensor') or 'unavailable')
        return
    if args.action == 'enable':
        if not sys.stdin.isatty():
            raise ValueError('Run interactively at the printer after testing.')
        base = args.moonraker.rstrip('/')
        token = check(data,base)
        print('Detector:',data['config']['detector'],data['config'].get('rule',''),data['tuning'])
        print('Confirmed runout can run PAUSE, including your park macro. No auto-resume.')
        print('Confirm a real tip test, supervised monitor-only print, lighting and sway checks,')
        print('and a working PAUSE macro. Stay present for the first protected print.')
        if input('Type TESTED to approve these exact settings: ').strip() != 'TESTED':
            raise ValueError('No change made.')
        fresh = status()
        if fresh['camera'] != data['camera'] or token != check(fresh,base):
            raise ValueError('Setup changed. Retest the active calibration.')
        tmp = key.with_suffix('.approved.tmp')
        tmp.write_text(token)
        tmp.replace(key)
    else:
        key.unlink(missing_ok=True)
    for _ in range(15):
        time.sleep(.3)
        fresh = status()
        target = args.action == 'enable'
        native = fresh.get('sensor') or {}
        if (fresh['camera'] == data['camera'] and fresh['sensor_pause'] is target
                and native.get('pause_allowed') is target):
            print('Verified: auto-pause enabled for future armed prints.' if target
                  else 'Verified: monitor only.')
            return
    raise ValueError('Setting written but not verified. Check sensor status and legacy --sensor-pause flags.')


if __name__ == '__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:
        sys.exit('StrandWatch: '+str(exc))
