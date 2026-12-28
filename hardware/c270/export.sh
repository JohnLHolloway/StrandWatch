#!/bin/sh
set -eu
cd "$(dirname "$0")"
for p in boom perch gauge plate; do
  openscad --hardwarnings --export-format binstl -D "part=\"$p\"" -o "SW-$p.stl" StrandWatch-C270.scad
done
