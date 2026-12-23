# SPDX-License-Identifier: GPL-3.0-or-later
"""The converter: every shape where the CAD had it, in the tree MoSim's docs describe, on joints that move the right way."""

from __future__ import annotations

import json

import numpy as np
import pytest
from fbx_reader import read
from sample_robot import BOXES, write

from cad2mosim_mod.convert import cli, convert

ARM = np.array([-0.01, 0, 0.29])  # the arm's joint in the robot at the exported pose, WPILib axes
LIFT = "Bot/elevator_pivot/elevator"


def build(tmp_path, **sample):
    result = convert(write(tmp_path / "sample.zip", **sample), tmp_path / "Bot", "Bot")
    return {m.name: m for m in result.mechanisms}, tmp_path / "Bot" / "Bot.fbx"


def corners(name):
    size, center, _ = BOXES[name]
    return np.array(np.meshgrid(*[(-s / 2, s / 2) for s in size])).reshape(3, -1).T + center


def in_unity(points):
    return np.c_[-points[:, 1], points[:, 2], points[:, 0]]


def assert_same_box(seen, points):
    want = in_unity(points)
    assert np.allclose(seen.points.min(0), want.min(0), atol=1e-5) and np.allclose(
        seen.points.max(0), want.max(0), atol=1e-5
    )


def about(axis, angle):
    """Unity's local rotation for the Inspector value ``angle`` (degrees) on one axis."""
    a = np.radians(angle)
    c, s = np.cos(a), np.sin(a)
    m = np.eye(4)
    m[:3, :3] = [[1, 0, 0], [0, c, -s], [0, s, c]] if axis == "X" else [[c, 0, s], [0, 1, 0], [-s, 0, c]]
    return m


def turned(points, axis, angle):
    """The CAD's own turn: right-handed, WPILib axes, degrees."""
    a = np.radians(angle)
    k = np.array(axis, dtype=float)
    return points * np.cos(a) + np.cross(k, points) * np.sin(a) + np.outer(points @ k, k) * (1 - np.cos(a))


def test_the_tree_and_the_exported_pose(tmp_path):
    _, fbx = build(tmp_path)
    seen = read(fbx)
    assert_same_box(seen["Bot/Drive/Model/chassis"], corners("chassis") + [0, 0, 0])
    assert_same_box(seen["Bot/Drive/Model/mast"], corners("mast") + [-0.10, 0, 0.14])
    assert_same_box(seen[f"{LIFT}/Model/carriage"], corners("carriage") + [-0.04, 0, 0.29])
    assert_same_box(seen[f"{LIFT}/arm_pivot/arm/Model/arm"], corners("arm") + ARM)
    assert_same_box(seen["Bot/turret_pivot/turret/Model/turret"], corners("turret") + [0.20, 0.15, 0.14])
    for path, s in seen.items():
        own = path.split("/")[-1]
        if path.endswith(f"/{own}_pivot/{own}"):
            assert np.allclose(s.local, np.eye(4)), f"{path} should start at 0"


def test_the_elevator_slides_along_its_y_and_carries_the_arm(tmp_path):
    mechanisms, fbx = build(tmp_path)
    lift = mechanisms["elevator"]
    assert (lift.motion, lift.axis, lift.parent) == ("slides", "Y", "Drive")
    assert lift.limits == [0, round(1.2 / 0.0254, 2)]
    up = np.eye(4)
    up[1, 3] = 1.2
    seen = read(fbx, {"elevator": up})
    assert_same_box(seen[f"{LIFT}/Model/carriage"], corners("carriage") + [-0.04, 0, 1.49])
    assert_same_box(seen[f"{LIFT}/arm_pivot/arm/Model/arm"], corners("arm") + ARM + [0, 0, 1.2])


def test_an_axis_pointing_down_still_slides_away_from_the_exported_pose(tmp_path):
    mechanisms, fbx = build(tmp_path, lift_axis="0 0 -1", lift_limits=(-1.2, 0))
    assert mechanisms["elevator"].limits == [0, round(1.2 / 0.0254, 2)]
    up = np.eye(4)
    up[1, 3] = 1.2
    assert_same_box(read(fbx, {"elevator": up})[f"{LIFT}/Model/carriage"], corners("carriage") + [-0.04, 0, 1.49])


def test_the_arm_turns_the_way_the_limits_say(tmp_path):
    mechanisms, fbx = build(tmp_path)
    arm = mechanisms["arm"]
    assert (arm.motion, arm.axis, arm.parent) == ("turns", "X", "elevator")
    # The mate runs -1.5 to 0.5 rad. The bigger side is the positive one, so it comes out turned around.
    assert arm.limits == [round(-np.degrees(0.5), 2), round(np.degrees(1.5), 2)]
    seen = read(fbx, {"arm": about("X", 60)})
    assert_same_box(seen[f"{LIFT}/arm_pivot/arm/Model/arm"], turned(corners("arm"), (0, 1, 0), -60) + ARM)


def test_a_turret_turns_about_an_upright_y(tmp_path):
    mechanisms, fbx = build(tmp_path)
    turret = mechanisms["turret"]
    assert (turret.motion, turret.axis, turret.limits) == ("turns", "Y", None)
    rest = read(fbx)["Bot/turret_pivot/turret"]
    assert np.allclose(rest.world[:3, 1], [0, 1, 0])
    seen = read(fbx, {"turret": about("Y", 30)})["Bot/turret_pivot/turret/Model/turret"]
    # Unity's positive Y turn is clockwise seen from above.
    assert_same_box(seen, turned(corners("turret"), (0, 0, 1), -30) + [0.20, 0.15, 0.14])


def test_repeated_parts_share_a_mesh_and_small_ones_are_joined(tmp_path):
    _, fbx = build(tmp_path)
    seen = read(fbx)
    left, right = seen["Bot/Drive/Model/wheel"], seen["Bot/Drive/Model/wheel_1"]
    assert left.mesh == right.mesh
    assert_same_box(left, corners("wheel") + [0.25, 0.28, 0.05])
    assert_same_box(right, corners("wheel") + [0.25, -0.28, 0.05])
    assert np.allclose(
        left.world[:3, 3], in_unity(np.array([[0.25, 0.28, 0.05]]))[0], atol=1e-6
    )  # origin at its middle
    assert_same_box(seen["Bot/Drive/Model/small_parts"], corners("clip") + [0, 0, 0.15])
    assert left.colors == ["cad_141414"]


def test_the_output_is_model_files_and_numbers_only_and_repeats(tmp_path):
    _, fbx = build(tmp_path)
    assert sorted(p.name for p in fbx.parent.iterdir()) == ["Bot.fbx", "MECHANISMS.md", "mechanisms.json"]
    sheet = json.loads((fbx.parent / "mechanisms.json").read_text(encoding="utf-8"))
    assert [m["name"] for m in sheet["mechanisms"]] == ["flap", "turret", "elevator", "arm"] or len(
        sheet["mechanisms"]
    ) == 4
    (tmp_path / "again").mkdir()
    _, again = build(tmp_path / "again")
    assert again.read_bytes() == fbx.read_bytes()


def test_the_command_explains_a_bad_export(tmp_path, capsys):
    bad = tmp_path / "notes.zip"
    bad.write_text("hello", encoding="utf-8")
    assert cli([str(bad), str(tmp_path / "out")]) == 2
    assert "not a readable zip" in capsys.readouterr().out


@pytest.mark.parametrize("limits", [None, (0, 0)])
def test_a_slider_without_useful_limits_still_converts(tmp_path, limits):
    mechanisms, _ = build(tmp_path, lift_limits=limits)
    assert mechanisms["elevator"].limits == (None if limits is None else [0, 0])


def test_a_subassembly_that_onshape_moved_twice_is_put_back(tmp_path):
    """The 2026 Kitbot's wheels and gearboxes: cad2ascope's repair has to reach the model, with its warning."""
    points = {}
    for moved_twice in (False, True):
        folder = tmp_path / str(moved_twice)
        folder.mkdir()
        result = convert(write(folder / "sample.zip", rollers_moved_twice=moved_twice), folder / "Bot", "Bot")
        assert any("in the wrong place" in w and "rollers" in w for w in result.warnings) == moved_twice
        points[moved_twice] = {path: s.points for path, s in read(result.model).items() if s.points is not None}
    assert points[True].keys() == points[False].keys()
    for path, right in points[False].items():
        assert np.allclose(np.sort(points[True][path], axis=0), np.sort(right, axis=0), atol=1e-5), path
