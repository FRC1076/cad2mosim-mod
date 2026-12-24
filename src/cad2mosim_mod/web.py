# SPDX-License-Identifier: GPL-3.0-or-later
"""What the web page's worker calls under Pyodide (web/python.js): one Onshape export in, one zip with the model out.

Calls take and return JSON text and bytes, so JavaScript never touches Python objects. Everything runs in Pyodide's
in-memory file system, so nothing leaves the student's computer. It also runs in desktop Python, which is how most of
the tests check it.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import traceback
import zipfile
from dataclasses import asdict
from pathlib import Path

import numpy as np
from cad2ascope import render
from cad2ascope.config import load_config
from cad2ascope.errors import CadError
from cad2ascope.export import Export
from cad2ascope.grouping import build_model
from cad2ascope.inspect_cmd import init_text, mechanisms
from cad2ascope.meshes import MESH_TYPES

from cad2mosim_mod import __version__
from cad2mosim_mod.convert import (
    MOVED_BACK,
    TO_UNITY,
    Result,
    convert,
    limits_from_pose,
    object_names,
    open_export,
    pivot,
    safe_name,
)
from cad2mosim_mod.fbx import Node
from cad2mosim_mod.mass import weightless_note

ZIP_TIME = (1980, 1, 1, 0, 0, 0)  # fixed, so the same export always zips to the same bytes
TRIANGLES = (10_000, 1_000_000)  # MoSim's docs say to stay under 1 million
TOO_BIG = (
    "The browser ran out of memory. Export again with Coarse chosen in Onshape's export window, close other tabs and "
    "try again."
)
LIGHT = "Weigh the robot and enter its weight in step 3, or give the parts materials in Onshape."
README = """\
{name}: a jointed robot model for a MoSimulator mod, made by cad2mosim-mod {version}

WHAT'S HERE
  {name}.fbx        the model
  MECHANISMS.md     each mechanism's axis, limits and weight; keep it open while you set up joints
  mechanisms.json   the same numbers, plus pivot positions and centers of mass

BRING IT INTO MOSIM'S PROJECT
  1. Make your modpack with Tools > Modding > Create Modpack Folder.
  2. Copy {name}.fbx into your robot's folder, and wait for Unity to import it.
  3. Open the empty robot prefab, drag the model in, right-click it and choose Unpack Completely.
  4. For each row in MECHANISMS.md, add a GenericJoint to the object with that name. Never move its _pivot parent.
  5. Carry on with colliders, rollers and the robot script from MoSim's docs: https://docs.mosimulator.com/modding/intro

The model holds your team's CAD. Publishing a mod shares it with everyone, so ask the team first.
"""

_work = Path("/work/out")


def _config(folder: Path, robot, text: str, name: str = "") -> Path:
    path = folder / "advantagescope.yaml"
    path.write_text(text or init_text(robot, name=name or None), encoding="utf-8", newline="\n")
    return path


def _check_zip(zip_path: Path) -> None:
    if zip_path.suffix.lower() != ".zip":
        raise CadError(f"{zip_path.name} is not a zip file. Choose the zip you downloaded from Onshape.")


def _check_meshes(export: Export) -> None:
    """Raise CadError if a part's shape is missing or in the wrong format. It finds the files, but doesn't read them."""
    for link in export.robot.links.values():
        for visual in link.visuals:
            found = export.resolve_mesh(visual.mesh)
            if found.suffix.lower() not in MESH_TYPES:
                raise CadError(f"{found.name} is in a format this page can't read. Export again with GLTF chosen.")


def look(zip_path: Path, config_text: str = "") -> dict:
    """What will move, before anything is built, with the names, axes and limits the model will have.

    ``mechanisms``: {name, mate, parent, motion, axis, limits, fix}. ``fix`` is what to change in Onshape, or "".
    ``still``: the mates that can move in Onshape but won't in the model.
    It reads no meshes, which would take a minute in a browser, so it calls build_model and not read_model: a
    subassembly that Onshape misplaced doesn't change the joints. It also can't tell that ascope_origin is upside down, and
    then a turret's limits can differ from the finished model's.
    """
    _check_zip(zip_path)
    with tempfile.TemporaryDirectory() as tmp, open_export(zip_path) as export:
        _check_meshes(export)
        cfg = load_config(_config(Path(tmp), export.robot, config_text))
        robot = build_model(export.robot, cfg)
        moving = {c.joint.name for c in robot.components}
        still = [j.name for j in export.robot.walk() if j.movable and j.name not in moving]
        facts = {m["joint"]: m for m in mechanisms(export.robot)["mates"]}
    names = object_names(robot.components)
    found = []
    for c, name in zip(robot.components, names, strict=True):
        _, axis, sign = pivot(c)
        limits = limits_from_pose(c.joint, sign)
        slides = c.joint.type == "prismatic"
        fix = ""
        if limits is None and not facts.get(c.joint.name, {}).get("endless"):
            fix = f"{c.joint.name} has no limits. Set them on the mate in Onshape, or you will have to measure them."
        elif limits is not None and limits[0] == limits[1]:
            fix = f"{c.joint.name} can't move, because its two limits are the same. Fix them in Onshape."
        elif limits is not None and not limits[0] <= 0 <= limits[1]:
            fix = f"{c.joint.name} was exported outside its own limits. Move it back inside them, then export again."
        found.append(
            {
                "name": name,
                "mate": c.joint.name,
                "parent": "Drive" if c.parent is None else names[c.parent],
                "motion": "slides" if slides else "turns",
                "axis": axis,
                "limits": limits,
                "fix": fix,
            }
        )
    return {"mechanisms": found, "still": still}


def picture(tree: Node) -> bytes:
    """A PNG of the finished model on a turntable, drawn from what the model file holds."""
    meshes = []

    def add(node: Node, above: np.ndarray) -> None:
        placed = above @ node.matrix
        for s in node.mesh.surfaces if node.mesh else []:
            points = s.vertices @ placed[:3, :3].T + placed[:3, 3]
            meshes.append(render.Mesh(points @ TO_UNITY[:3, :3], s.faces, np.array(s.color, dtype=float) / 255))
        for child in node.children:
            add(child, placed)

    add(tree, np.eye(4))
    floor = render._turntable(np.vstack([m.vertices for m in meshes])) if meshes else []
    return render.png_bytes(render.render(meshes + floor))


def run(
    zip_path: Path,
    work: Path,
    config_text: str = "",
    robot_name: str = "",
    triangles=None,
    progress=None,
    robot_mass=None,
) -> dict:
    """Make the zip for one export, in ``work``. Raises CadError for what a student must fix.

    ``robot_mass`` is in kg, or None for the CAD's. In the answer, ``moved_back`` holds the warnings that a person has to
    look at, and ``notes`` the rest.
    """
    _check_zip(zip_path)
    stage = progress or (lambda _text: None)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    robot_name = robot_name.strip()
    if robot_name and not safe_name(robot_name):
        raise CadError("The robot's name needs at least one letter or number, for example Robot2027.")
    if triangles is not None and not TRIANGLES[0] <= triangles <= TRIANGLES[1]:
        raise CadError(f"The number of triangles must be between {TRIANGLES[0]:,} and {TRIANGLES[1]:,}.")
    config = None
    if config_text:
        config = work / "advantagescope.yaml"
        config.write_text(config_text, encoding="utf-8", newline="\n")
    stage("Making the model")
    made: Result = convert(zip_path, work / "model", robot_name, config, triangles, robot_mass)
    stage("Drawing a picture of it")
    (work / "picture.png").write_bytes(picture(made.tree))
    stage("Zipping")
    files = {p.name: p.read_bytes() for p in sorted((work / "model").iterdir())}
    files["README.txt"] = README.format(name=made.name, version=__version__).encode("utf-8")
    with zipfile.ZipFile(work / "model.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            entry = zipfile.ZipInfo(f"{made.name}/{name}", ZIP_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            z.writestr(entry, data)
    return {
        "name": made.name,
        "zip_name": f"{made.name}-mosim-mod.zip",
        "parts": made.parts,
        "triangles": made.triangles,
        "mass_lb": round(made.drive["mass_lb"] + sum(m.mass_lb for m in made.mechanisms), 1),
        "mechanisms": [asdict(m) for m in made.mechanisms],
        "drive_lb": made.drive["mass_lb"],
        "mass_note": made.mass_note,
        "light_note": weightless_note(made.weightless, LIGHT) if made.weightless and robot_mass is None else "",
        "weightless": made.weightless,
        "moved_back": [w for w in made.warnings if MOVED_BACK in w],
        "notes": [w for w in made.warnings if MOVED_BACK not in w],
    }


# ---- what the worker calls ----


def _answer(work) -> str:
    """JSON: what ``work`` returns, or {"error", "fatal"}. After a fatal error, Python can't be trusted."""
    try:
        return json.dumps(work())
    except CadError as e:
        text = re.sub(
            r"\S*/(advantagescope\.yaml)", r"\1", str(e)
        )  # our own temporary folder means nothing to a student
        return json.dumps({"error": text, "fatal": False})
    except MemoryError:
        return json.dumps({"error": TOO_BIG, "fatal": True})
    except Exception as e:  # noqa: BLE001 (every failure goes back to the page as a message)
        detail = "".join(traceback.format_exception_only(type(e), e)).strip()
        return json.dumps(
            {"error": f"Something went wrong inside cad2mosim-mod ({detail}). Please show a mentor.", "fatal": True}
        )


def inspect(zip_path: str, config_text: str = "") -> str:
    return _answer(lambda: look(Path(zip_path), config_text))


def build(zip_path: str, options: str = "{}", progress=None) -> str:
    """``options`` is JSON: config, name, triangles and robot_mass (kg, or null)."""
    o = json.loads(options)
    return _answer(
        lambda: run(
            Path(zip_path),
            _work,
            o.get("config", ""),
            o.get("name", ""),
            o.get("triangles"),
            progress,
            o.get("robot_mass"),
        )
    )


def download() -> bytes:
    return (_work / "model.zip").read_bytes()


def drawing() -> bytes:
    return (_work / "picture.png").read_bytes()
