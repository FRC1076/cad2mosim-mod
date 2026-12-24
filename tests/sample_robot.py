# SPDX-License-Identifier: GPL-3.0-or-later
"""A small made-up robot in the layout Onshape exports.

An elevator (j_elevator, 1.2 m) sits on a square chassis. An arm (j_arm) turns on its carriage, a flap (j_flap) turns on
the chassis, and a turret (j_turret) turns about a vertical axis. Two identical wheels share one mesh file.

Usage: python tests/sample_robot.py <zip to write>
"""

from __future__ import annotations

import math
import sys
import zipfile
from pathlib import Path

import trimesh

# link: (size, center in the link's frame, color)
BOXES = {
    "chassis": ((0.70, 0.60, 0.10), (0, 0, 0.09), (40, 60, 160, 255)),
    "mast": ((0.05, 0.40, 1.30), (0, 0, 0.65), (170, 170, 175, 255)),
    "carriage": ((0.06, 0.36, 0.20), (0, 0, 0), (200, 40, 40, 255)),
    "arm": ((0.40, 0.08, 0.05), (0.20, 0, 0), (240, 180, 30, 255)),
    "turret": ((0.20, 0.10, 0.06), (0.05, 0, 0.03), (120, 60, 160, 255)),
    "wheel": ((0.10, 0.04, 0.10), (0, 0, 0), (20, 20, 20, 255)),
    "clip": ((0.01, 0.01, 0.02), (0, 0, 0), (90, 90, 95, 255)),
    "flap": ((0.05, 0.30, 0.20), (0, 0, 0.10), (30, 150, 70, 255)),
}
INERTIAL = '<inertial><mass value="2"/><origin xyz="0 0 0" rpy="0 0 0"/><inertia ixx="0.1" ixy="0" ixz="0" iyy="0.1" iyz="0" izz="0.1"/></inertial>'


def joint(name: str, kind: str, parent: str, child: str, xyz: str, axis: str = "", limits: tuple | None = None) -> str:
    inside = f'<parent link="{parent}"/><child link="{child}"/><origin xyz="{xyz}" rpy="0 0 0"/>'
    if axis:
        inside += f'<axis xyz="{axis}"/>'
    if limits:
        inside += f'<limit lower="{limits[0]}" upper="{limits[1]}" effort="0" velocity="0"/>'
    return f'<joint name="{name}" type="{kind}">{inside}</joint>'


ROLLERS_AT = (0.40, 0.0, 0.30)  # where the roller pair sits on the robot


def rollers(moved_twice: bool) -> tuple[str, str]:
    """A subassembly in one link: two wheels, 0.1 m apart. With ``moved_twice``, its meshes are already on the robot."""
    x, y, z = ROLLERS_AT if moved_twice else (0, 0, 0)
    wheels = "".join(
        f'<visual><origin xyz="{x} {y + side} {z}" rpy="0 0 0"/><geometry><mesh filename="meshes/wheel.glb"/></geometry></visual>'
        for side in (-0.05, 0.05)
    )
    at = " ".join(str(v) for v in ROLLERS_AT)
    return f'<link name="rollers">{wheels}{INERTIAL}</link>', joint("rollers_mount", "fixed", "chassis", "rollers", at)


def write(
    path: Path,
    lift_axis: str = "0 0 1",
    lift_limits: tuple | None = (0, 1.2),
    rollers_moved_twice: bool | None = None,
    no_material: tuple[str, ...] = (),
    no_mass: tuple[str, ...] = (),
) -> Path:
    """``rollers_moved_twice``: None leaves the rollers out; True writes them the way Onshape sometimes misplaces them.
    ``no_material``: links that weigh 1 kg/m^3, as Onshape writes them. ``no_mass``: links with no weight at all."""

    def inertial(name: str) -> str:
        if name in no_mass:
            return ""
        if name in no_material:
            return INERTIAL.replace('mass value="2"', f'mass value="{math.prod(BOXES[name][0]):.9f}"')
        return INERTIAL

    links = [
        f'<link name="{n}"><visual><origin xyz="0 0 0" rpy="0 0 0"/><geometry><mesh filename="meshes/{n}.glb"/></geometry></visual>{inertial(n)}</link>'
        for n in BOXES
    ]
    links.append(links[list(BOXES).index("wheel")].replace('link name="wheel"', 'link name="wheel_1"'))
    joints = [
        joint("ascope_origin_frame", "fixed", "chassis", "ascope_origin", "0 0 0"),
        joint("mast_mount", "fixed", "chassis", "mast", "-0.10 0 0.14"),
        joint("j_elevator", "prismatic", "mast", "carriage", "0.06 0 0.15", lift_axis, lift_limits),
        joint("j_arm", "revolute", "carriage", "arm", "0.03 0 0", "0 1 0", (-1.5, 0.5)),
        joint("j_flap", "revolute", "chassis", "flap", "-0.30 0 0.14", "0 1 0", (-1.0, 0)),
        joint("j_turret", "continuous", "chassis", "turret", "0.20 0.15 0.14", "0 0 -1"),
        joint("wheel_mount", "fixed", "chassis", "wheel", "0.25 0.28 0.05"),
        joint("wheel_mount_1", "fixed", "chassis", "wheel_1", "0.25 -0.28 0.05"),
        joint("clip_mount", "fixed", "chassis", "clip", "0 0 0.15"),
    ]
    if rollers_moved_twice is not None:
        link, mount = rollers(rollers_moved_twice)
        links.append(link)
        joints.append(mount)
    urdf = '<?xml version="1.0"?>\n<robot name="sample_elevator">\n' + "\n".join(
        [*links, f'<link name="ascope_origin">{INERTIAL}</link>', *joints, "</robot>\n"]
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("robot.urdf"), urdf)
        for name, (size, center, color) in BOXES.items():
            box = trimesh.creation.box(size)
            box.apply_translation(center)
            box.visual = trimesh.visual.TextureVisuals(
                material=trimesh.visual.material.PBRMaterial(baseColorFactor=color)
            )
            z.writestr(zipfile.ZipInfo(f"meshes/{name}.glb"), box.export(file_type="glb"))
    return path


if __name__ == "__main__":
    write(Path(sys.argv[1]))
