# StrandWatch · C270 top-rail boom / Rev A

**Fit prototype, not physically tested.** A two-piece adjustable perch for the original Logitech C270 folding clip. Designed around a stationary, horizontal 20 mm wide T/V-slot top face with an accessible center slot, as on many Ender 3 V2 top crossbars. The design does not attach to the moving X gantry or touch the filament. Check your particular rail, accessories and clip before printing.

![Assembly, dimensions and fitting sequence](assembly.png)

## Check the sightline before printing

1. With the printer **idle, cold and powered off**, find a clear 66 × 19 mm footprint on the top face, away from the spool holder, guide, end bolts and braces. Allow extra room for the 25 mm wide arm and the camera. The arm projects **perpendicular** to the crossbar, forward or rearward, not along its length. You can slide the foot along the slot. If there is no clear location, don't remove a structural bolt to make one.
2. Make a paper or cardboard mock-up. Mark the slot centerline, then a pivot 125 mm out from it. The clip edge is a further 27 mm out, **55 mm above the top of the rail** with the perch straight. Hold the stock clip there on a stack of card about 8 mm thick. Support the camera by hand; never balance it over the bed. Check that the hinge can aim down and in toward the straight strand below the guide. Use a separate USB camera viewer with the printer off if needed. This bracket will not reproduce a view from below the crossbar; if the tilt is insufficient, stop here. Changing the arm length does not lower the camera.
3. Try the other pivot settings or slide sideways to put the strand against a clear wall, not the frame or spool. Look for a straight, in-focus stretch at least 4 pixels wide. Confirm the complete 164 mm projection of the boom, even at its shortest setting, will clear moving parts, cables and a full spool. The plate swivels about a vertical bolt; pitch comes from the C270 hinge, not the arm.
4. Print **SW-gauge.stl** first. The 66 × 19 mm foot has the actual 44 mm hole pitch and two 5.6 mm bores. The narrow check tab tests 8 mm thickness and 39 mm height, not full clip stability. Check bolt access, grip and rail engagement. The gauge is not a camera mount.

## Files and printing

| File | Purpose | Size in mm |
| --- | --- | --- |
| SW-gauge.stl | Standalone fit check | 66 × 19 × 49 |
| SW-plate.stl | Both final parts, prearranged, one copy each | 139 × 173.5 × 45 |
| SW-boom.stl | Separate rail arm | 66 × 173.5 × 10 |
| SW-perch.stl | Separate clip perch | 76 × 51 × 45 |
| StrandWatch-C270.scad | Parametric OpenSCAD source | mm |

Use the plate **or** the individual parts, not both. Import as millimeters at 100%. The parts already face the bed; use by-layer printing. Suggested starting point: 0.4 mm nozzle, 0.20 mm layers, 5 walls, 5 top/bottom layers, 30–35% gyroid, no supports. PLA Pro for an indoor fit test away from heat, or well-tuned PETG. Keep the flat mating surfaces flat. Inspect the slice, especially the foot, pivot, narrow tie slots and first layer. Check layer bonding and cracks before use. Do not compensate for hole fit by scaling the whole part.

## Hardware (not printed)

- 2 × **M5 T-nuts** compatible with the actual slot (typically 6 mm slot on 20 series). 2 × M5 socket screws and flat washers. M5 × 16 is a starting point, not a universal fit: through 10 mm plastic and a 1 mm washer, about 5 mm projects into the rail. Check actual nut engagement and bottom clearance. Select another length if necessary. A bottomed-out screw can feel tight without clamping.
- 1 × **M5 × 25** pivot screw, 2 flat washers (about 10 mm OD) and 1 thin M5 nyloc nut. Through the 16 mm stack and washers, allow the thread to clear the locking insert. Check clearance below the boom; use a longer screw only if needed.
- Small ties up to 3 mm wide for cable relief and securing the clip, plus a short independent camera safety tether to the fixed frame. Optional thin non-slip pad if the clip needs it. Do not rely on the USB cable to catch the camera.

## Assemble and test

1. Deburr holes, inspect the slot and fit the foot flat with both T-nuts engaged. Keep all printer structural fasteners in place. Tighten evenly by hand. Do not crush the print.
2. Put the perch on top of the boom, vertical blade toward the far end. Use **one** pivot hole: 100 / 125 / 150 mm from slot center. Place a washer under the bolt head and another below the boom against the locknut. Set yaw and tighten until the perch cannot twist under light hand pressure. Check for cable and screw clearance again after rotating.
3. Hang the camera on the 8 mm blade like a monitor, lens facing the filament. Use the hinge for tilt. Secure the stock clip with the perch slots, add a short independent tether and anchor the USB lead through the paired arm slots. Leave slack at the hinge, away from the filament, lead screw and entire gantry travel. If anything can slip, sag, or obstruct motion, remove the mount before operating the printer.
4. Confirm full travel clearance with the printer off, without forcing any axis. Verify sightline and focus in StrandWatch, calibrate and test in **monitor-only** mode. Recheck clamps and tilt after the first supervised print and periodically for creep. This accessory is optional; no software changes are required.

## Edit and rebuild

Open StrandWatch-C270.scad in OpenSCAD 2021.01 or newer. Select part = assembly or exploded for preview. The gray rail and bolt heads are context only. Set part to boom, perch, gauge or plate for export. The reach and yaw parameters affect preview only; edit setbacks to change the three hole locations. The blade variable sets clip thickness. Check overlaps, fit and screw length after any change. The plate arrangement and gauge are designed for the supplied dimensions.

Run **./export.sh** then **python3 check.py** in this directory. The checks verify paired directed edges, nonzero triangle area, shell counts, build-plane placement, bounds and plate volume. They cannot establish load capacity or camera fit. No G-code is included.

MIT license · see LICENSE in the repository or kit.
