# SPDX-License-Identifier: GPL-3.0-or-later
"""Read a .dae back the way Unity shows it, without using cad2mosim_mod.dae, so the tests check the file itself."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

NS = "{http://www.collada.org/2005/11/COLLADASchema}"
MIRROR = np.diag([-1.0, 1.0, 1.0, 1.0])  # what Unity's importer does


@dataclass
class Seen:
    path: str
    local: np.ndarray
    world: np.ndarray
    points: np.ndarray | None = None  # in the robot, Unity's axes
    mesh: str = ""
    colors: list[str] = field(default_factory=list)


def read(path: Path, pose: dict[str, np.ndarray] | None = None) -> dict[str, Seen]:
    """Every object by its path. ``pose`` replaces the local placement of the named mechanisms."""
    doc = ET.parse(path).getroot()
    points = {}
    for g in doc.iter(NS + "geometry"):
        name = g.get("id")
        array = next(a for a in g.iter(NS + "float_array") if a.get("id") == f"{name}-p-a")
        points[name] = np.array(array.text.split(), dtype=float).reshape(-1, 3) * [-1, 1, 1]
    seen: dict[str, Seen] = {}

    def visit(node, parent: str, world: np.ndarray) -> None:
        m = node.find(NS + "matrix")
        local = np.eye(4) if m is None else MIRROR @ np.array(m.text.split(), dtype=float).reshape(4, 4) @ MIRROR
        if parent.endswith(f"/{node.get('name')}_pivot"):  # a mechanism, not a part that has the same name
            local = (pose or {}).get(node.get("name"), local)
        path = f"{parent}/{node.get('name')}".lstrip("/")
        assert path not in seen, f"two objects at {path}"
        s = seen[path] = Seen(path, local, world @ local)
        g = node.find(NS + "instance_geometry")
        if g is not None:
            s.mesh = g.get("url")[1:]
            s.points = points[s.mesh] @ s.world[:3, :3].T + s.world[:3, 3]
            s.colors = [i.get("symbol") for i in g.iter(NS + "instance_material")]
        for child in node.findall(NS + "node"):
            visit(child, path, s.world)

    for node in doc.find(f"{NS}library_visual_scenes/{NS}visual_scene").findall(NS + "node"):
        visit(node, "", np.eye(4))
    return seen
