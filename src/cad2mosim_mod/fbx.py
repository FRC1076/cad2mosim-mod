# SPDX-License-Identifier: GPL-3.0-or-later
"""Write a binary FBX file with a tree of named objects, shared meshes and one material per color.

FBX because Unity's URP gives FBX materials its own shader. It leaves Collada (.dae) ones on the old Standard shader, which
draws magenta (docs/findings.md).

Everything here is given in Unity's coordinates (+X right, +Y up, +Z front, left-handed, meters). Unity's importer negates
X, so the file holds the mirror image: S @ v for points and S @ M @ S for placements, with S = diag(-1, 1, 1).
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

MIRROR = np.diag([-1.0, 1.0, 1.0, 1.0])
VERSION = 7400
# FBX readers check these against the creation time, so all of them are fixed. It also makes files repeatable.
CREATED = "1970-01-01 10:00:00:000"
FILE_ID = bytes.fromhex("28b32aebb624ccc2bfc8b02aa92bfcf1")
FOOTER_ID = bytes.fromhex("fabcab09d0c8d466b176fb831cf7267e")
FOOTER_END = bytes.fromhex("f85a8c6adef5d97eece90ce3758f290b")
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


# ---- the binary container: a tree of records, each with a name, typed values and more records ----


def _value(v) -> bytes:
    if isinstance(v, bool):
        return b"C" + struct.pack("<?", v)
    if isinstance(v, np.ndarray):
        kind, dtype = ("d", "<f8") if v.dtype.kind == "f" else ("i", "<i4")
        data = zlib.compress(np.ascontiguousarray(v, dtype=dtype).tobytes(), 6)
        return kind.encode() + struct.pack("<III", v.size, 1, len(data)) + data
    if isinstance(v, bytes):
        return b"R" + struct.pack("<I", len(v)) + v
    if isinstance(v, str):
        data = v.encode("utf-8")
        return b"S" + struct.pack("<I", len(data)) + data
    if isinstance(v, float):
        return b"D" + struct.pack("<d", v)
    return b"I" + struct.pack("<i", v) if -(2**31) <= v < 2**31 else b"L" + struct.pack("<q", v)


class Id(int):
    """An object number, always stored as 64 bits."""


@dataclass
class Record:
    name: str
    values: tuple = ()
    records: list[Record] = field(default_factory=list)

    def write(self, start: int) -> bytes:
        name = self.name.encode("ascii")
        values = b"".join(b"L" + struct.pack("<q", v) if isinstance(v, Id) else _value(v) for v in self.values)
        at = start + 13 + len(name) + len(values)
        inside = []
        for r in self.records:
            inside.append(r.write(at))
            at += len(inside[-1])
        if self.records or not self.values:
            inside.append(bytes(13))
            at += 13
        return struct.pack("<IIIB", at, len(self.values), len(values), len(name)) + name + values + b"".join(inside)


def _properties(*rows: tuple) -> Record:
    return Record("Properties70", (), [Record("P", row) for row in rows])


def _vector(name: str, values) -> tuple:
    return (name, name, "", "A", *(float(v) for v in values))


def _placement(matrix: np.ndarray) -> list[tuple]:
    """An FBX node's translation, rotation (degrees, X then Y then Z) and scale."""
    m = MIRROR @ matrix @ MIRROR
    scale = np.linalg.norm(m[:3, :3], axis=0)
    r = m[:3, :3] / scale
    if not np.allclose(r.T @ r, np.eye(3), atol=1e-5) or np.linalg.det(r) < 0:
        raise ValueError("A part's placement is skewed or mirrored, which FBX can't hold.")
    y = np.arcsin(np.clip(-r[2, 0], -1, 1))
    if abs(r[2, 0]) < 1 - 1e-9:
        x, z = np.arctan2(r[2, 1], r[2, 2]), np.arctan2(r[1, 0], r[0, 0])
    else:
        x, z = np.arctan2(-r[1, 2], r[1, 1]), 0.0
    degrees = np.round(np.degrees([x, y, z]), 9) + 0.0
    rows = [("InheritType", "enum", "", "", 1)]
    rows.append(_vector("Lcl Translation", np.round(m[:3, 3], 9) + 0.0))
    rows.append(_vector("Lcl Rotation", degrees))
    rows.append(_vector("Lcl Scaling", np.where(np.abs(scale - 1) < 1e-5, 1.0, scale)))
    return rows


def _geometry(number: Id, mesh: Mesh) -> Record:
    offsets = np.cumsum([0, *(len(s.vertices) for s in mesh.surfaces)])
    faces = np.vstack([np.asarray(s.faces) + o for s, o in zip(mesh.surfaces, offsets, strict=False)]).astype(np.int32)
    corners = faces.copy()
    corners[:, 2] = -corners[:, 2] - 1  # a negative number ends each polygon
    points = np.vstack([s.vertices for s in mesh.surfaces]) @ MIRROR[:3, :3]
    normals = np.vstack([s.normals for s in mesh.surfaces]) @ MIRROR[:3, :3]
    which = np.repeat(np.arange(len(mesh.surfaces), dtype=np.int32), [len(s.faces) for s in mesh.surfaces])

    def layer(name: str, mapping: str, reference: str, data: str, values: np.ndarray) -> Record:
        head = [Record("Version", (101,)), Record("Name", ("",))]
        head += [Record("MappingInformationType", (mapping,)), Record("ReferenceInformationType", (reference,))]
        return Record(name, (0,), [*head, Record(data, (values,))])

    return Record(
        "Geometry",
        (number, "\x00\x01Geometry", "Mesh"),
        [
            Record("GeometryVersion", (124,)),
            Record("Vertices", (np.round(points, 7).ravel() + 0.0,)),
            Record("PolygonVertexIndex", (corners.ravel(),)),
            layer("LayerElementNormal", "ByVertice", "Direct", "Normals", np.round(normals, 5).ravel() + 0.0),
            layer("LayerElementMaterial", "ByPolygon", "IndexToDirect", "Materials", which),
            Record(
                "Layer",
                (0,),
                [
                    Record("Version", (100,)),
                    *(
                        Record("LayerElement", (), [Record("Type", (kind,)), Record("TypedIndex", (0,))])
                        for kind in ("LayerElementNormal", "LayerElementMaterial")
                    ),
                ],
            ),
        ],
    )


def _linear(value: int) -> float:
    """A color channel from the 0-255 (sRGB) scale people pick colors on, as linear light.

    MoSim's project uses linear color, and there URP's FBX importer takes the file's colors as linear.
    """
    v = value / 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _material(number: Id, color: Color) -> Record:
    rgb = [round(_linear(v), 9) for v in color[:3]]
    alpha = color[3] / 255
    return Record(
        "Material",
        (number, f"{color_name(color)}\x00\x01Material", ""),
        [
            Record("Version", (102,)),
            Record("ShadingModel", ("Phong",)),
            Record("MultiLayer", (0,)),
            _properties(
                ("DiffuseColor", "Color", "", "A", *rgb),
                ("DiffuseFactor", "Number", "", "A", 1.0),
                ("SpecularFactor", "Number", "", "A", 0.0),
                ("TransparencyFactor", "Number", "", "A", 1.0 - alpha),
                ("Opacity", "Number", "", "A", alpha),
            ),
        ],
    )


def write(root: Node, path: Path) -> None:
    numbers = iter(range(1_000_000, 10**9))
    objects, links = [], []
    meshes: dict[int, Id] = {}
    materials: dict[Color, Id] = {}
    counts = {"Model": 0, "Geometry": 0, "Material": 0}

    def add(record: Record) -> None:
        objects.append(record)
        counts[record.name] += 1

    def visit(node: Node, parent: Id) -> None:
        number = Id(next(numbers))
        kind = "Mesh" if node.mesh else "Null"
        body = [Record("Version", (232,)), _properties(*_placement(node.matrix)), Record("Culling", ("CullingOff",))]
        add(Record("Model", (number, f"{node.name}\x00\x01Model", kind), body))
        links.append(("OO", number, parent))
        if node.mesh:
            if id(node.mesh) not in meshes:
                meshes[id(node.mesh)] = Id(next(numbers))
                add(_geometry(meshes[id(node.mesh)], node.mesh))
            links.append(("OO", meshes[id(node.mesh)], number))
            for surface in node.mesh.surfaces:
                if surface.color not in materials:
                    materials[surface.color] = Id(next(numbers))
                    add(_material(materials[surface.color], surface.color))
                links.append(("OO", materials[surface.color], number))
        for child in node.children:
            visit(child, number)

    visit(root, Id(0))
    axes = [
        ("UpAxis", 1),
        ("UpAxisSign", 1),
        ("FrontAxis", 2),
        ("FrontAxisSign", 1),
        ("CoordAxis", 0),
        ("CoordAxisSign", 1),
    ]
    settings = [(name, "int", "Integer", "", value) for name, value in axes]
    settings += [
        (name, "double", "Number", "", 100.0) for name in ("UnitScaleFactor", "OriginalUnitScaleFactor")
    ]  # meters
    types = [Record("ObjectType", ("GlobalSettings",), [Record("Count", (1,))])]
    types += [Record("ObjectType", (name,), [Record("Count", (n,))]) for name, n in counts.items()]
    document = [_properties(("SourceObject", "object", "", "")), Record("RootNode", (Id(0),))]
    top = [
        Record(
            "FBXHeaderExtension",
            (),
            [
                Record("FBXHeaderVersion", (1003,)),
                Record("FBXVersion", (VERSION,)),
                Record("Creator", ("cad2mosim-mod",)),
            ],
        ),
        Record("FileId", (FILE_ID,)),
        Record("CreationTime", (CREATED,)),
        Record("Creator", ("cad2mosim-mod",)),
        Record("GlobalSettings", (), [Record("Version", (1000,)), _properties(*settings)]),
        Record("Documents", (), [Record("Count", (1,)), Record("Document", (Id(999_999), "Scene", "Scene"), document)]),
        Record("References"),
        Record("Definitions", (), [Record("Version", (100,)), Record("Count", (1 + sum(counts.values()),)), *types]),
        Record("Objects", (), objects),
        Record("Connections", (), [Record("C", link) for link in links]),
        Record("Takes", (), [Record("Current", ("",))]),
    ]
    with path.open("wb") as f:
        f.write(b"Kaydara FBX Binary  \x00\x1a\x00" + struct.pack("<I", VERSION))
        for record in top:
            f.write(record.write(f.tell()))
        f.write(bytes(13) + FOOTER_ID + bytes(4))
        f.write(bytes((-f.tell()) % 16 or 16))
        f.write(struct.pack("<I", VERSION) + bytes(120) + FOOTER_END)
