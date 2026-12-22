# SPDX-License-Identifier: GPL-3.0-or-later
"""Read an .fbx back the way Unity shows it, without using cad2mosim_mod.fbx, so the tests check the file itself."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

MIRROR = np.diag([-1.0, 1.0, 1.0, 1.0])  # what Unity's importer does


@dataclass
class Seen:
    path: str
    local: np.ndarray
    world: np.ndarray
    points: np.ndarray | None = None  # in the robot, Unity's axes
    mesh: int = 0
    corners: np.ndarray | None = None  # the mesh's own box, for comparing with Unity's bounds
    colors: list[str] = field(default_factory=list)


def records(data: bytes, at: int, end: int):
    while at < end:
        stop, count, _, length = struct.unpack_from("<IIIB", data, at)
        if stop == 0:
            return
        name = data[at + 13 : at + 13 + length].decode()
        at += 13 + length
        values = []
        for _ in range(count):
            kind = chr(data[at])
            at += 1
            if kind in "SR":
                (n,) = struct.unpack_from("<I", data, at)
                raw = data[at + 4 : at + 4 + n]
                values.append(raw.decode() if kind == "S" else raw)
                at += 4 + n
            elif kind in "di":
                n, packed, size = struct.unpack_from("<III", data, at)
                raw = data[at + 12 : at + 12 + size]
                values.append(
                    np.frombuffer(zlib.decompress(raw) if packed else raw, "<f8" if kind == "d" else "<i4", n)
                )
                at += 12 + size
            else:
                code = {"I": "<i", "L": "<q", "D": "<d", "C": "<?"}[kind]
                values.append(struct.unpack_from(code, data, at)[0])
                at += struct.calcsize(code)
        yield name, values, list(records(data, at, stop))
        at = stop


def everything(data: bytes) -> list:
    """All that the file holds, with each mesh's triangles in a fixed order.

    cad2ascope may list the same triangles in another order on another kind of computer (seen on Linux in CI: two
    triangles swapped in 5 of the sample's meshes). The model is the same, so only that order is left out.
    """

    def plain(name: str, values: list, inside: list) -> tuple:
        if name == "Geometry":
            parts = {n: (v, i) for n, v, i in inside}
            corners = parts["PolygonVertexIndex"][0]
            color = next(v for n, v, _ in parts["LayerElementMaterial"][1] if n == "Materials")
            rows = np.column_stack([corners[0].reshape(-1, 3), color[0]])
            rows = rows[np.lexsort(rows.T[::-1])]
            corners[0], color[0] = rows[:, :3].ravel(), rows[:, 3]
        values = [v.tolist() if isinstance(v, np.ndarray) else v for v in values]
        return name, values, [plain(*r) for r in inside]

    return [plain(*r) for r in records(data, 27, len(data))]


def turn(degrees) -> np.ndarray:
    (cx, cy, cz), (sx, sy, sz) = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    x = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    y = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    return np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]) @ y @ x


def read(path: Path, pose: dict[str, np.ndarray] | None = None) -> dict[str, Seen]:
    """Every object by its path. ``pose`` replaces the local placement of the named mechanisms."""
    data = path.read_bytes()
    assert data.startswith(b"Kaydara FBX Binary  \x00\x1a\x00")
    top = {name: inside for name, _, inside in records(data, 27, len(data))}
    models, points, colors, children = {}, {}, {}, {}
    for name, values, inside in top["Objects"]:
        parts = {n: (v, i) for n, v, i in inside}
        if name == "Geometry":
            points[values[0]] = parts["Vertices"][0][0].reshape(-1, 3) * [-1, 1, 1]
            assert parts["PolygonVertexIndex"][0][0].reshape(-1, 3)[:, 2].max() < 0
        elif name == "Material":
            p = {v[0]: v[4:] for _, v, _ in parts["Properties70"][1]}
            shown = [12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055 for v in p["DiffuseColor"]]
            name = values[1].split("\x00")[0]
            assert name[4:10] == "".join(f"{round(255 * v):02X}" for v in shown), f"{name} would show another color"
            colors[values[0]] = name
        else:
            p = {v[0]: v[4:] for _, v, _ in parts["Properties70"][1]}
            m = np.eye(4)
            m[:3, :3] = turn(p["Lcl Rotation"]) * p["Lcl Scaling"]
            m[:3, 3] = p["Lcl Translation"]
            models[values[0]] = (values[1].split("\x00")[0], MIRROR @ m @ MIRROR)
    for _, (_, child, parent), _ in top["Connections"]:
        children.setdefault(parent, []).append(child)
    seen: dict[str, Seen] = {}

    def visit(number: int, parent: str, world: np.ndarray) -> None:
        name, local = models[number]
        if parent.endswith(f"/{name}_pivot"):  # a mechanism, not a part that has the same name
            local = (pose or {}).get(name, local)
        path = f"{parent}/{name}".lstrip("/")
        assert path not in seen, f"two objects at {path}"
        s = seen[path] = Seen(path, local, world @ local)
        for child in children.get(number, []):
            if child in points:
                s.mesh = child
                s.points = points[child] @ s.world[:3, :3].T + s.world[:3, 3]
                lo, hi = points[child].min(0), points[child].max(0)
                box = np.array(np.meshgrid(*zip(lo, hi, strict=True))).reshape(3, -1).T
                s.corners = box @ s.world[:3, :3].T + s.world[:3, 3]
            elif child in colors:
                s.colors.append(colors[child])
            else:
                visit(child, path, s.world)

    for number in children[0]:
        visit(number, "", np.eye(4))
    return seen
