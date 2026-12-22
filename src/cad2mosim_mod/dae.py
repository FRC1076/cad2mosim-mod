# SPDX-License-Identifier: GPL-3.0-or-later
"""Write a Collada (.dae) file with a tree of named objects, shared meshes and one material per color.

Everything here is given in Unity's coordinates (+X right, +Y up, +Z front, left-handed, meters). Unity's importer negates
X, so the file holds the mirror image: S @ v for points and S @ M @ S for placements, with S = diag(-1, 1, 1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np

MIRROR = np.diag([-1.0, 1.0, 1.0, 1.0])
Color = tuple[int, int, int, int]


@dataclass
class Surface:
    """The triangles of one color. Triangles wind the way they do in a right-handed frame, before mirroring."""

    color: Color
    vertices: np.ndarray
    normals: np.ndarray
    faces: np.ndarray


@dataclass
class Mesh:
    surfaces: list[Surface]

    @property
    def triangles(self) -> int:
        return sum(len(s.faces) for s in self.surfaces)


@dataclass
class Node:
    name: str
    matrix: np.ndarray = field(default_factory=lambda: np.eye(4))  # relative to the parent
    mesh: Mesh | None = None  # the same Mesh object on two nodes is written once
    children: list[Node] = field(default_factory=list)

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


def color_name(color: Color) -> str:
    return "cad_" + "".join(f"{v:02X}" for v in (color if color[3] < 255 else color[:3]))


def _numbers(values: np.ndarray, digits: int) -> str:
    return " ".join(f"{v:.{digits}g}" for v in (np.round(np.asarray(values, dtype=float), 7) + 0.0).ravel())


def _source(name: str, values: np.ndarray) -> str:
    return (
        f'<source id="{name}"><float_array id="{name}-a" count="{values.size}">{_numbers(values, 7)}</float_array>'
        f'<technique_common><accessor source="#{name}-a" count="{len(values)}" stride="3"><param name="X" type="float"/>'
        '<param name="Y" type="float"/><param name="Z" type="float"/></accessor></technique_common></source>'
    )


def _geometry(name: str, mesh: Mesh) -> str:
    flip = MIRROR[:3, :3]
    parts, groups, offset = [], [], 0
    for s in mesh.surfaces:
        faces = " ".join(map(str, (np.asarray(s.faces) + offset).ravel()))
        groups.append(
            f'<triangles count="{len(s.faces)}" material="{color_name(s.color)}">'
            f'<input semantic="VERTEX" source="#{name}-v" offset="0"/><input semantic="NORMAL" source="#{name}-n" offset="0"/>'
            f"<p>{faces}</p></triangles>"
        )
        parts.append(s)
        offset += len(s.vertices)
    vertices = np.vstack([s.vertices for s in parts]) @ flip
    normals = np.vstack([s.normals for s in parts]) @ flip
    return (
        f'<geometry id="{name}" name="{name}"><mesh>{_source(name + "-p", vertices)}{_source(name + "-n", normals)}'
        f'<vertices id="{name}-v"><input semantic="POSITION" source="#{name}-p"/></vertices>{"".join(groups)}</mesh></geometry>'
    )


def write(root: Node, path: Path) -> None:
    meshes: dict[int, tuple[str, Mesh]] = {}
    colors: set[Color] = set()
    for node in root.walk():
        if node.mesh and id(node.mesh) not in meshes:
            meshes[id(node.mesh)] = (f"mesh{len(meshes)}", node.mesh)
            colors |= {s.color for s in node.mesh.surfaces}

    ids = iter(range(10**9))

    def xml(node: Node) -> str:
        matrix = MIRROR @ node.matrix @ MIRROR
        inside = "" if np.allclose(matrix, np.eye(4), atol=1e-12) else f"<matrix>{_numbers(matrix, 9)}</matrix>"
        if node.mesh:
            binds = "".join(
                f'<instance_material symbol="{color_name(s.color)}" target="#{color_name(s.color)}"/>'
                for s in node.mesh.surfaces
            )
            inside += (
                f'<instance_geometry url="#{meshes[id(node.mesh)][0]}"><bind_material><technique_common>{binds}'
                "</technique_common></bind_material></instance_geometry>"
            )
        inside += "".join(xml(c) for c in node.children)
        return f'<node id="node{next(ids)}" name={quoteattr(node.name)} type="NODE">{inside}</node>\n'

    effects, materials = [], []
    for color in sorted(colors):
        name = color_name(color)
        rgba = " ".join(f"{v / 255:.6g}" for v in color)
        see_through = f"<transparency><float>{color[3] / 255:.6g}</float></transparency>" if color[3] < 255 else ""
        effects.append(
            f'<effect id="{name}-fx"><profile_COMMON><technique sid="common"><lambert><diffuse><color>{rgba}</color></diffuse>'
            f"{see_through}</lambert></technique></profile_COMMON></effect>\n"
        )
        materials.append(f'<material id="{name}" name="{name}"><instance_effect url="#{name}-fx"/></material>\n')

    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(
            '<?xml version="1.0" encoding="utf-8"?>\n<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">\n'
        )
        f.write("<asset><created>2026-01-01T00:00:00</created><modified>2026-01-01T00:00:00</modified>")
        f.write('<unit name="meter" meter="1"/><up_axis>Y_UP</up_axis></asset>\n')
        f.write(f"<library_effects>\n{''.join(effects)}</library_effects>\n")
        f.write(f"<library_materials>\n{''.join(materials)}</library_materials>\n<library_geometries>\n")
        for name, mesh in meshes.values():
            f.write(_geometry(name, mesh) + "\n")
        f.write(f'</library_geometries>\n<library_visual_scenes><visual_scene id="scene" name="scene">\n{xml(root)}')
        f.write(
            '</visual_scene></library_visual_scenes>\n<scene><instance_visual_scene url="#scene"/></scene>\n</COLLADA>\n'
        )
