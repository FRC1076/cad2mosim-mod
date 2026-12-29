# SPDX-License-Identifier: GPL-3.0-or-later
"""The converter: every shape where the CAD had it, in the tree MoSim's docs describe, on joints that move the right way."""

from __future__ import annotations

import json
import zipfile

import numpy as np
import pytest
from cad2ascope.errors import CadError
from cad2ascope.mass import GroupMass
from fbx_reader import read
from sample_robot import BOXES, write

from cad2mosim_mod.convert import MOVED_BACK, cli, convert, only_for_cameras
from cad2mosim_mod.mass import KG_TO_LB, weightless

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
        told = [w for w in result.warnings if MOVED_BACK in w and "rollers" in w]
        assert len(told) == moved_twice
        sheet = (folder / "Bot" / "MECHANISMS.md").read_text(encoding="utf-8")
        assert "preview" not in sheet and ("in the finished model" in sheet) == moved_twice
        points[moved_twice] = {path: s.points for path, s in read(result.model).items() if s.points is not None}
    assert points[True].keys() == points[False].keys()
    for path, right in points[False].items():
        assert np.allclose(np.sort(points[True][path], axis=0), np.sort(right, axis=0), atol=1e-5), path


def test_warnings_about_cameras_are_left_out_but_not_about_the_origin():
    """In cad2ascope's own words, so a new release that changes them fails here."""
    from cad2ascope.connectors import _notes

    unclear = ("cam_front", "bracket", np.eye(4), None)
    for warning in _notes([("cam_front", 0.4)], [unclear], "ascope_origin"):
        assert only_for_cameras(warning)
    (moved, untold) = _notes([("ascope_origin", 0.4)], [("ascope_origin", *unclear[1:])], "ascope_origin")
    assert MOVED_BACK in moved and not only_for_cameras(moved) and not only_for_cameras(untold)


def test_a_warning_never_points_at_a_file_this_tool_does_not_write(tmp_path):
    result = convert(write(tmp_path / "sample.zip", lift_limits=None), tmp_path / "Bot", "Bot")
    (warning,) = [w for w in result.warnings if "no mate limits" in w]
    assert "preview" not in warning and "sweep log" not in warning


def weigh(tmp_path, robot_mass=None, **sample):
    """Each object's weight in kg, and the result."""
    result = convert(write(tmp_path / "sample.zip", **sample), tmp_path / "Bot", "Bot", robot_mass=robot_mass)
    pounds = {"Drive": result.drive["mass_lb"]} | {m.name: m.mass_lb for m in result.mechanisms}
    return {name: lb / KG_TO_LB for name, lb in pounds.items()}, result


# The flap is 0.003 m3 and the arm 0.0016 m3, and at 1 kg/m3 they weigh 3 g and 1.6 g.
LIGHT = {"no_material": ("arm", "flap")}


def test_the_missing_mass_goes_into_the_parts_with_no_material(tmp_path):
    cad, before = weigh(tmp_path, **LIGHT)
    real, after = weigh(tmp_path, robot_mass=50, **LIGHT)
    missing = 50 - sum(cad.values())
    assert sum(real.values()) == pytest.approx(50, abs=0.02)
    assert real["Drive"] == cad["Drive"] and real["elevator"] == cad["elevator"]
    assert real["flap"] - cad["flap"] == pytest.approx(missing * 30 / 46, abs=0.02)
    assert real["arm"] - cad["arm"] == pytest.approx(missing * 16 / 46, abs=0.02)
    assert before.mass_note == "" and before.weightless == after.weightless == ["flap", "arm"]
    sheet = (tmp_path / "Bot" / "MECHANISMS.md").read_text(encoding="utf-8")
    assert "50.0 kg (110.2 lb)" in sheet and "The biggest first: flap, arm." in sheet and "CAD weight" not in sheet
    assert "`Bot.fbx` holds no weights" in sheet
    assert json.loads((tmp_path / "Bot" / "mechanisms.json").read_text(encoding="utf-8"))["robot_mass_kg"] == 50


@pytest.mark.parametrize(
    ("robot_mass", "sample", "words"),
    [
        (9, LIGHT, "less than the CAD"),  # the CAD is 14 kg
        (9, {}, "less than the CAD"),  # the CAD is 18 kg
        (36, {}, "no parts without a material"),
    ],
)
def test_otherwise_every_weight_changes_alike(tmp_path, robot_mass, sample, words):
    cad, _ = weigh(tmp_path, **sample)
    real, result = weigh(tmp_path, robot_mass=robot_mass, **sample)
    assert words in result.mass_note
    for name, kg in cad.items():
        assert real[name] == pytest.approx(kg * robot_mass / sum(cad.values()), abs=0.01)


def test_the_robot_mass_changes_only_the_weights(tmp_path):
    folder = tmp_path / "Bot"
    weigh(tmp_path, **LIGHT)
    model, sheet = (folder / "Bot.fbx").read_bytes(), json.loads((folder / "mechanisms.json").read_text())
    assert "robot_mass_kg" not in sheet and "flap," not in (folder / "MECHANISMS.md").read_text(encoding="utf-8")
    weigh(tmp_path, robot_mass=50, **LIGHT)
    after = json.loads((folder / "mechanisms.json").read_text())
    assert (folder / "Bot.fbx").read_bytes() == model and after.pop("robot_mass_kg") == 50
    for entry in (sheet["drive"], after["drive"], *sheet["mechanisms"], *after["mechanisms"]):
        del entry["mass_lb"]
    assert after == sheet


@pytest.mark.parametrize("robot_mass", [0, -5, float("nan"), float("inf")])
def test_an_impossible_robot_mass_is_refused(tmp_path, robot_mass):
    with pytest.raises(CadError, match="more than 0"):
        weigh(tmp_path, robot_mass=robot_mass)


def test_a_mechanism_with_no_mass_at_all_is_named(tmp_path):
    _, result = weigh(tmp_path, no_mass=("flap",))
    assert result.weightless == ["flap"]
    with pytest.raises(CadError, match="no mass at all for flap"):
        weigh(tmp_path, robot_mass=50, no_mass=("flap",))


def test_copies_of_a_weightless_part_are_counted():
    base = GroupMass(no_material=[("belt", 1.0), ("belt_1", 1.0), ("plate_1650", 3.0)])
    assert weightless([base, GroupMass(no_mass=["cord"], no_material=[("belt__2___1_", 1.0)])]) == [
        "cord",
        "plate_1650",
        "belt x3",
    ]


def test_the_command_takes_the_robot_mass(tmp_path, capsys):
    export, out = str(write(tmp_path / "sample.zip", **LIGHT)), str(tmp_path / "out")
    assert cli([export, out]) == 0
    said = capsys.readouterr().out
    assert "weigh almost nothing in the export: flap, arm." in said and "--robot-mass" in said
    assert cli([export, out, "--robot-mass", "50"]) == 0
    said = capsys.readouterr().out
    assert "50.0 kg (110.2 lb)" in said and "pass --robot-mass" not in said
    assert cli([export, out, "--robot-mass", "-1"]) == 2


def damage(path):
    """The same files, compressed, with the biggest one's data broken and the zip's list of files left alone."""
    with zipfile.ZipFile(path) as z:
        files = {name: z.read(name) for name in z.namelist()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
        entry = max(z.infolist(), key=lambda i: i.compress_size)
    broken = bytearray(path.read_bytes())
    start = entry.header_offset + 30 + len(entry.filename)
    broken[start : start + 40] = b"\xff" * 40
    path.write_bytes(broken)
    return path


def test_a_zip_damaged_inside_is_explained(tmp_path):
    with pytest.raises(CadError, match="sample.zip is damaged"):
        convert(damage(write(tmp_path / "sample.zip")), tmp_path / "Bot")
