# SPDX-License-Identifier: GPL-3.0-or-later
"""Turn an Onshape export into one jointed model file for a MoSimulator robot mod.

cad2ascope (its pinned release) reads the export, finds the mechanisms, puts the robot in the WPILib frame and reduces
the meshes. This module arranges the result the way MoSim's modding docs set robots up:

    Robot
      Drive                 everything that doesn't move
        Model               one object per CAD part, plus one "small_parts"
      arm_pivot             placed and turned to the joint; never moves
        arm                 its rotation and position are 0; this is what moves
          Model
          elevator_pivot    a mechanism that rides on the arm
            elevator ...

A turning mechanism turns about its own X, or its own Y if the axis is vertical (a turret). A sliding one slides along its
own Y. Those are the axes MoSim's docs ask for. Output is model files and numbers only: no Unity script, no MoSim code.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from cad2ascope import __version__ as ascope_version
from cad2ascope.config import load_config
from cad2ascope.errors import CadError
from cad2ascope.export import load_export
from cad2ascope.grouping import build_model
from cad2ascope.inspect_cmd import init_text
from cad2ascope.mass import group_masses, set_masses
from cad2ascope.meshes import GroupMesh, Part, heights_in_frame, place_groups
from cad2ascope.reduce import reduce_groups

from cad2mosim_mod import __version__
from cad2mosim_mod.fbx import Mesh, Node, Surface, write

# WPILib (+X front, +Y left, +Z up, right-handed) -> Unity (+X right, +Y up, +Z front, left-handed).
TO_UNITY = np.array([[0, -1, 0, 0], [0, 0, 1, 0], [1, 0, 0, 0], [0, 0, 0, 1]], dtype=float)
SMALL_PART_M = 0.030  # parts smaller than this in every direction are joined into one object per mechanism
VERTICAL_DEGREES = 1.0
METERS_TO_INCHES = 1 / 0.0254
KG_TO_LB = 1 / 0.45359237


@dataclass
class Mechanism:
    name: str
    mate: str
    motion: str  # "turns" or "slides"
    axis: str  # the mechanism's own axis it moves about or along: "X" or "Y"
    parent: str  # the mechanism it rides on, or "Drive"
    limits: list[float] | None  # from the exported pose: degrees, or inches
    position_m: list[float]  # the pivot, from the robot's origin, in Unity's axes
    parts: int
    triangles: int
    mass_lb: float
    center_of_mass_m: list[float] | None  # in the mechanism's own axes


@dataclass
class Result:
    name: str
    model: Path
    mechanisms: list[Mechanism]
    drive: dict
    parts: int
    triangles: int
    warnings: list[str] = field(default_factory=list)
    tree: Node | None = None  # what the model file holds


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]+", "_", text).strip("_-")


def unity_matrix(wpilib: np.ndarray) -> np.ndarray:
    return TO_UNITY @ wpilib @ TO_UNITY.T


def pivot(component) -> tuple[np.ndarray, str, float]:
    """The joint's placement in the robot (Unity's axes), the axis letter to use, and +1 or -1: whether positive on that axis
    is the mate's positive direction. Positive is the way the mechanism has more room to move from the exported pose."""
    joint = component.joint
    axis = component.T0[:3, :3] @ np.asarray(joint.axis, dtype=float)
    axis = TO_UNITY[:3, :3] @ (axis / np.linalg.norm(axis))
    turns = joint.type != "prismatic"
    if turns:
        axis = -axis  # Unity is left-handed, so the same turn has the opposite axis
    sign = 1.0
    if joint.type != "continuous" and None not in (joint.lower, joint.upper) and abs(joint.lower) > abs(joint.upper):
        sign = -1.0
    along = axis * sign
    vertical = math.degrees(math.acos(min(1.0, abs(along[1])))) < VERTICAL_DEGREES
    if turns and vertical and along[1] < 0:
        along, sign = -along, -sign  # a turret's Y always points up
    letter = "X" if turns and not vertical else "Y"

    # Keep the other two axes as close to the robot's as the joint allows.
    if letter == "X":
        x = along
        y = np.array([0.0, 1.0, 0.0]) - x[1] * x
        y /= np.linalg.norm(y)
        z = np.cross(x, y)
    else:
        y = along
        ahead = np.array([0.0, 0.0, 1.0]) if abs(y[2]) < 0.99 else np.array([0.0, 1.0, 0.0])
        z = ahead - (ahead @ y) * y
        z /= np.linalg.norm(z)
        x = np.cross(y, z)
    placed = np.eye(4)
    placed[:3, :3] = np.column_stack([x, y, z])
    placed[:3, 3] = TO_UNITY[:3, :3] @ component.T0[:3, 3]
    return placed, letter, sign


def object_names(components) -> list[str]:
    """Each mechanism's object name: its mate's, without j_, and different from every other object's."""
    names = ["Drive", "Model"]
    for c in components:
        base = own = safe_name(c.joint.name.removeprefix("j_")) or c.joint.name
        n = 1
        while own in names:
            n += 1
            own = f"{base}_{n}"
        names.append(own)
    return names[2:]


def limits_from_pose(joint, sign: float) -> list[float] | None:
    """The mate's limits in degrees or inches, the way ``pivot`` turned its axis."""
    if joint.type == "continuous" or None in (joint.lower, joint.upper):
        return None
    unit = METERS_TO_INCHES if joint.type == "prismatic" else math.degrees(1)
    return _round(sorted((joint.lower * sign * unit, joint.upper * sign * unit)), 2)


def separate_parts(groups: list[GroupMesh], cfg, warnings) -> list[list[tuple[list[Part], list]]]:
    """Each group's parts with their reduced meshes, still in each part's own frame, so repeated parts stay identical.

    cad2ascope joins a group's parts by color. Handing it one group per part, with no placement, keeps them apart, and its
    triangle limit still counts the whole robot.
    """
    singles, owner = [], []
    for gi, group in enumerate(groups):
        by_source: dict[tuple[str, int], list[Part]] = {}
        for part in group.parts:
            by_source.setdefault(part.source, []).append(part)
        for pieces in by_source.values():
            unplaced = [Part(p.name, p.mesh, p.color, p.label, p.source, p.local, np.eye(4)) for p in pieces]
            singles.append(GroupMesh(f"{len(singles)}.glb", group.links, unplaced))
            owner.append((gi, pieces))
    reduced, _ = reduce_groups(singles, cfg, warnings)
    out: list[list] = [[] for _ in groups]
    for (gi, pieces), one in zip(owner, reduced, strict=True):
        meshes = [m for m in one.meshes if len(m.mesh.faces)]
        if meshes:
            out[gi].append((pieces, meshes))
    return out


class ModelBuilder:
    """Makes the Model object of each mechanism, sharing one mesh between repeated parts."""

    def __init__(self) -> None:
        self.shared: dict[tuple, tuple[Mesh, np.ndarray]] = {}

    def shared_mesh(self, pieces: list[Part], meshes: list) -> tuple[Mesh, np.ndarray]:
        key = tuple(id(p.local) for p in pieces) + tuple(len(m.mesh.faces) for m in meshes)
        if key not in self.shared:
            points = np.vstack([m.mesh.vertices for m in meshes])
            center = (points.min(axis=0) + points.max(axis=0)) / 2
            axes = TO_UNITY[:3, :3].T
            surfaces = [
                Surface(m.color, (m.mesh.vertices - center) @ axes, m.mesh.vertex_normals @ axes, m.mesh.faces)
                for m in meshes
            ]
            self.shared[key] = (Mesh(surfaces), center)
        return self.shared[key]

    def model(self, parts: list, from_robot: np.ndarray) -> Node:
        """``from_robot`` takes a point in the robot (Unity's axes) to the mechanism's own axes."""
        node = Node("Model")
        small: dict[tuple, list[tuple]] = {}
        names: set[str] = set()
        for pieces, meshes in parts:
            points = np.vstack([p.mesh.vertices for p in pieces])
            placement = pieces[0].matrix
            if np.max(np.ptp(points, axis=0)) < SMALL_PART_M:
                to_mechanism = from_robot @ TO_UNITY @ placement
                turn = to_mechanism[:3, :3] / np.cbrt(abs(np.linalg.det(to_mechanism[:3, :3])))
                for m in meshes:
                    vertices = m.mesh.vertices @ to_mechanism[:3, :3].T + to_mechanism[:3, 3]
                    small.setdefault(m.color, []).append((vertices, m.mesh.vertex_normals @ turn.T, m.mesh.faces))
                continue
            mesh, center = self.shared_mesh(pieces, meshes)
            centered = placement.copy()
            centered[:3, 3] = placement[:3, :3] @ center + placement[:3, 3]
            name = base = safe_name(pieces[0].source[0]) or "part"
            n = 1
            while name in names:
                n += 1
                name = f"{base}_{n}"
            names.add(name)
            node.children.append(Node(name, from_robot @ unity_matrix(centered), mesh))
        if small:
            surfaces = []
            for color, pieces in sorted(small.items()):
                offsets = np.cumsum([0, *(len(v) for v, _, _ in pieces)])
                faces = np.vstack([f + o for (_, _, f), o in zip(pieces, offsets, strict=False)])
                surfaces.append(
                    Surface(color, np.vstack([v for v, _, _ in pieces]), np.vstack([n for _, n, _ in pieces]), faces)
                )
            node.children.append(Node("small_parts", mesh=Mesh(surfaces)))
        return node


def _round(values, digits: int = 4) -> list[float]:
    return [round(float(v), digits) + 0.0 for v in values]


def convert(
    export_path: Path, out: Path, name: str = "", config: Path | None = None, triangles: int | None = None
) -> Result:
    """Write ``out``/<name>.fbx, mechanisms.json and MECHANISMS.md. Raises CadError for what a student must fix."""
    with tempfile.TemporaryDirectory() as tmp, load_export(export_path) as export:
        if config is None:
            config = Path(tmp) / "advantagescope.yaml"
            config.write_text(init_text(export.robot, name=name.strip() or None), encoding="utf-8")
        cfg = load_config(config)
        name = safe_name(name or cfg.robot.name) or "Robot"
        robot = build_model(export.robot, cfg, lambda: heights_in_frame(export, cfg.robot.origin_frame))
        groups = place_groups(robot, export)
        masses = group_masses(robot, export, set_masses(cfg.mass))
        mesh_cfg = cfg.mesh
        if triangles:
            mesh_cfg = replace(mesh_cfg, triangle_budget=triangles)
        parts = separate_parts(groups, mesh_cfg, robot.warnings)

    builder = ModelBuilder()
    root = Node(name)
    drive = Node("Drive", children=[builder.model(parts[0], np.eye(4))])
    root.children.append(drive)
    movers: list[Node] = []
    placements: list[np.ndarray] = []
    mechanisms = []
    for i, (c, own) in enumerate(zip(robot.components, object_names(robot.components), strict=True)):
        placed, axis, sign = pivot(c)
        model = builder.model(parts[i + 1], np.linalg.inv(placed))
        mover = Node(own, children=[model])
        parent = root if c.parent is None else movers[c.parent]
        parent_placed = np.eye(4) if c.parent is None else placements[c.parent]
        parent.children.append(Node(f"{own}_pivot", np.linalg.inv(parent_placed) @ placed, children=[mover]))
        movers.append(mover)
        placements.append(placed)

        mass = masses[i + 1]
        center = None
        if mass.center is not None:
            center = _round((np.linalg.inv(placed) @ TO_UNITY @ [*mass.center, 1.0])[:3])
        mechanisms.append(
            Mechanism(
                own,
                c.joint.name,
                "slides" if c.joint.type == "prismatic" else "turns",
                axis,
                "Drive" if c.parent is None else mechanisms[c.parent].name,
                limits_from_pose(c.joint, sign),
                _round(placed[:3, 3]),
                len(model.children),
                sum(p.mesh.triangles for p in model.children),
                round(mass.mass * KG_TO_LB, 2),
                center,
            )
        )

    out.mkdir(parents=True, exist_ok=True)
    model_path = out / f"{name}.fbx"
    write(root, model_path)
    base_mass = masses[0]
    base_model = drive.children[0]
    drive_info = {
        "parts": len(base_model.children),
        "triangles": sum(p.mesh.triangles for p in base_model.children),
        "mass_lb": round(base_mass.mass * KG_TO_LB, 2),
        "center_of_mass_m": None if base_mass.center is None else _round((TO_UNITY @ [*base_mass.center, 1.0])[:3]),
    }
    warnings = [w for w in robot.warnings if not w.startswith("Camera ") and "photonvision" not in w]
    result = Result(
        name,
        model_path,
        mechanisms,
        drive_info,
        drive_info["parts"] + sum(m.parts for m in mechanisms),
        drive_info["triangles"] + sum(m.triangles for m in mechanisms),
        warnings,
        root,
    )
    sheet = {
        "cad2mosim_mod": __version__,
        "cad2ascope": ascope_version,
        "robot": name,
        "model": model_path.name,
        "drive": drive_info,
        "mechanisms": [m.__dict__ for m in mechanisms],
    }
    (out / "mechanisms.json").write_text(json.dumps(sheet, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "MECHANISMS.md").write_text(describe(result), encoding="utf-8", newline="\n")
    return result


def describe(r: Result) -> str:
    """The page to read next to Unity's Inspector while setting up joints."""
    lines = [
        f"# {r.name}: mechanisms",
        "",
        f"`{r.model.name}` has {r.parts} objects and {r.triangles:,} triangles. Its origin is the robot's center, on the floor.",
        "",
        "| Object | Rides on | Motion | Limits from the exported pose | CAD weight |",
        "| --- | --- | --- | --- | --- |",
        f"| `Drive` | | doesn't move | | {r.drive['mass_lb']:.1f} lb |",
    ]
    for m in r.mechanisms:
        unit = "in" if m.motion == "slides" else "°"
        limits = "none set" if m.limits is None else f"{m.limits[0]:g} to {m.limits[1]:g} {unit}"
        verb = "slides along" if m.motion == "slides" else "turns about"
        lines.append(f"| `{m.name}` | `{m.parent}` | {verb} its {m.axis} | {limits} | {m.mass_lb:.1f} lb |")
    lines += [
        "",
        "Each object sits inside `<name>_pivot`, which holds its place. Move the object itself, never the pivot. "
        "At 0 it is where Onshape had it when you exported.",
        "",
        "Weights are from the CAD, so parts with no material in Onshape count for almost nothing. "
        "`mechanisms.json` has the same numbers, plus pivot positions and centers of mass.",
    ]
    if r.warnings:
        lines += ["", "## Notes about the CAD", "", *(f"- {w}" for w in r.warnings)]
    return "\n".join(lines) + "\n"


def cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cad2mosim-mod", description="Turn an Onshape export into a jointed model for a MoSim mod."
    )
    ap.add_argument("export", type=Path, help="the zip Onshape exported (URDF, GLTF, Coarse)")
    ap.add_argument("out", type=Path, help="the folder to write")
    ap.add_argument("--name", default="", help="the robot's name (default: the name in the export)")
    ap.add_argument("--config", type=Path, help="this robot's cad2ascope config, if it has one")
    ap.add_argument("--triangles", type=int, help="about how many triangles to allow (default: 300,000)")
    args = ap.parse_args(argv)
    try:
        r = convert(args.export, args.out, args.name, args.config, args.triangles)
    except CadError as e:
        print(e)
        return 2
    print((args.out / "MECHANISMS.md").read_text(encoding="utf-8"))
    print(f"Wrote {r.model} ({r.model.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
