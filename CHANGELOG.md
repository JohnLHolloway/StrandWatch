# StrandWatch 1.0.0

First full release of the local webcam filament monitor for Klipper.

- Draw one box or two to four independent zones. Choose all zones empty or any one continuously empty. Directional tracking remains available.
- Adjust brightness, contrast, sharpness, loaded-frame count and confirmation time in Settings. Preview the result without changing the camera itself.
- View live readings and replay recent events locally. No cloud service, trained model, GPIO or additional filament sensor required.
- Use the optional native Klipper sensor for the Mainsail indicator, persistent switch and print-scoped pause handling. Optional Monitor and Settings pages can be embedded in Mainsail.
- New installs monitor only. Native pause permission is granted locally for a tested calibration, not by the browser. Editing an approved calibration revokes that permission. Never automatically resumes a print.

## Install or upgrade

Start with [installation](INSTALL.md), then choose the [native sensor](klipper/README.md) and [embedded Mainsail pages](integrations/mainsail/README.md) if desired. The download includes source, installer, tests, documentation and the optional C270 mount. Python 3.10+ and Pillow are required.

Upgrading from 0.7.0-beta.1 requires no calibration migration or changes to Klipper or nginx. Back up your installation first, keep your camera URL and service flags, and upgrade while idle. Existing approvals for unchanged settings persist. Older releases should review the setup and upgrade instructions before enabling control.

## Validation and limitations

Camera presence and the Mainsail interface were checked on a live setup. The automated tests exercise simulated runouts and mocked printer control. A physical runout during a print has not been validated. Before enabling automatic pausing, verify your PAUSE macro, test a loose filament end and camera faults, and observe a supervised print in monitor mode. A strand leaving the view can resemble runout; camera failures disarm detection. This is not jam detection or a safety device.
