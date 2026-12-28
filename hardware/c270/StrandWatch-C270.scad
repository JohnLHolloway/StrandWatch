// StrandWatch • C270 top-rail boom • revision A • millimetres
// MIT. Select a part and use F6 / Export STL. No external libraries.
part = "assembly"; // [assembly, boom, perch, gauge, plate, exploded]
reach = 125; // [100,125,150]
yaw = 0; // [-40:1:40]
bolt_pitch = 44;
hole = 5.6;
blade = 8;  // thickness of the simulated monitor edge
blade_width = 76;
blade_height = 39;
boom_z = 10;
base_z = 6;
setbacks = [100,125,150];
$fn = 48;
e = 0.1;

module rounded(w,l,r,h) {
    linear_extrude(height=h) hull()
        for(x=[-1,1],y=[-1,1]) translate([x*(w/2-r),y*(l/2-r)]) circle(r=r);
}
module bore(x,y,h) {
    translate([x,y,-e]) cylinder(d=hole,h=h+2*e);
    translate([x,y,-e]) cylinder(d1=hole+1.2,d2=hole,h=.7);
}
module tie(x,y,h) {
    translate([x,y,-e]) rounded(3.6,6.6,1.4,h+2*e);
}
module foot() {
    difference() {
        rounded(bolt_pitch+22,19,4,boom_z);
        for(i=[-1,1]) bore(i*bolt_pitch/2,0,boom_z);
    }
}
module boom() {
    difference() {
        union() {
            foot();
            hull() {
                translate([0,6,0]) rounded(32,10,4,boom_z);
                translate([0,35,0]) rounded(25,10,4,boom_z);
            }
            translate([0,91,0]) rounded(25,146,9,boom_z);
        }
        for(y=setbacks) bore(0,y,boom_z);
        // Thread a tie up and back through the paired windows.
        for(y=[36,73],x=[-6.1,6.1]) tie(x,y,boom_z);
    }
}
module rib(side) {
    translate([side*(blade_width/2-3),0,base_z-e])
        rotate([90,0,90]) linear_extrude(height=4,center=true)
            polygon([[14,0],[28,0],[28,14]]);
}
module perch() {
    difference() {
        union() {
            hull() {
                translate([0,0,0]) cylinder(r=14,h=base_z);
                translate([0,24,0]) rounded(blade_width,26,5,base_z);
            }
            translate([0,27,base_z-e]) rounded(blade_width,blade,2,blade_height+e);
            for(i=[-1,1]) rib(i);
        }
        bore(0,0,base_z);
        for(i=[-1,1]) tie(i*22,15,base_z);
    }
}
// Small rail and clip check: 66 x 19 footprint; matching blade and bores.
module gauge() {
    foot();
    translate([0,0,boom_z-e]) rounded(28,blade,2,blade_height+e);
}
module assembly(gap=0) {
    color("#283b51") boom();
    translate([0,reach,boom_z+gap]) rotate([0,0,yaw]) color("#21b4a5") perch();
    // Context only: generic rail and bolt heads, not for export.
    %translate([0,0,-10]) cube([180,20,20],center=true);
    %for(i=[-1,1]) translate([i*bolt_pitch/2,0,boom_z]) cylinder(d=10,h=4);
    %translate([0,reach,boom_z+gap+base_z]) cylinder(d=10,h=4);
}
assert(hole>=5.2 && hole<=6.2 && blade>=6 && blade<=12);
assert(blade_width>=68 && blade_width<=90 && bolt_pitch>=42);
if(part=="boom") boom();
else if(part=="perch") perch();
else if(part=="gauge") gauge();
else if(part=="plate") {
    translate([-42,0,0]) boom();
    translate([26,60,0]) perch();
}
else if(part=="assembly") assembly();
else if(part=="exploded") assembly(28);
else assert(false,"Unknown part");
