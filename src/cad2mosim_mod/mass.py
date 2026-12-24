# SPDX-License-Identifier: GPL-3.0-or-later AND BSD-3-Clause
"""Bring the model to the robot's real weight, and name the parts that have none.

Onshape exports a part with no material at almost no weight. cad2ascope finds those parts (its mass.py).

``set_robot_mass`` is adapted from cad2yaps (https://github.com/FRC1076/cad2yaps, src/cad2yaps/convert.py), so both tools
share out a robot's mass the same way. Its license:

Copyright (c) 2026, The Pioneer Robotics Developers

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""

from __future__ import annotations

import math
import re

from cad2ascope.errors import CadError
from cad2ascope.mass import GroupMass

KG_TO_LB = 1 / 0.45359237


def check_robot_mass(kg: float) -> None:
    if not (math.isfinite(kg) and kg > 0):
        raise CadError("The robot's mass must be a number more than 0.")


def _both(kg: float) -> str:
    return f"{kg:.1f} kg ({kg * KG_TO_LB:.1f} lb)"


def set_robot_mass(groups: list[GroupMass], names: list[str], target: float) -> str:
    """Bring the robot to its real mass, in kg. Returns a note that says how.

    The missing mass is mostly in the parts with no material, so each group gets a share of it by their volume. If
    there are none, or the robot is lighter than its CAD, every group is scaled alike. A group's center of mass stays put.
    """
    if unknown := [n for g, n in zip(groups, names, strict=True) if g.mass <= 0 and g.no_mass]:
        raise CadError(
            f"The export gives no mass at all for {', '.join(unknown)}, so the robot's mass can't be shared out. "
            "Give those parts materials in Onshape and export again, or convert without the robot's mass."
        )
    total = sum(g.mass for g in groups)
    if total <= 0:
        raise CadError("The export has no mass in it. Give the parts materials in Onshape and export again.")
    volume = sum(v for g in groups for _, v in g.no_material)
    share_by_volume = target > total and volume > 0
    for g in groups:
        if g.mass <= 0:
            continue
        own = sum(v for _, v in g.no_material)
        factor = (g.mass + own / volume * (target - total)) / g.mass if share_by_volume else target / total
        g.mass *= factor
        g.inertia = g.inertia * factor
    changed = f"The robot's mass is {_both(target)}, as you entered it. The CAD's total is {_both(total)}. "
    if share_by_volume:
        return changed + "The missing mass went into the parts with no material in Onshape, by their size."
    if target > total:
        return (
            changed
            + "The export shows no parts without a material, so all the weights were raised by the same percentage."
        )
    if target < total:
        return changed + (
            "That is less than the CAD, so all the weights were lowered by the same percentage. "
            "Check the number and its unit, and that the export has no extra parts in it."
        )
    return changed + "They are the same, so nothing changed."


def weightless(groups: list[GroupMass]) -> list[str]:
    """The parts that weigh nothing, or almost nothing, in the export: the biggest first, with copies counted."""
    copies: dict[str, list[tuple[float, str]]] = {}
    for name, volume in [p for g in groups for p in [*((n, math.inf) for n in g.no_mass), *g.no_material]]:
        base = re.sub(r"(__\d{1,3}_)*(_\d{1,3})?$", "", name) or name  # Onshape names copies bolt_1 or bolt__2_
        copies.setdefault(base, []).append((-volume, name))
    order = sorted((min(same)[0], base, same) for base, same in copies.items())
    return [f"{base} x{len(same)}" if len(same) > 1 else same[0][1] for _, base, same in order]


def weightless_note(parts: list[str], what_to_do: str, most: int = 8) -> str:
    more = f" and {len(parts) - most} more" if len(parts) > most else ""
    return f"These parts weigh almost nothing in the export: {', '.join(parts[:most])}{more}. {what_to_do}"
