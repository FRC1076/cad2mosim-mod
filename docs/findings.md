# Findings (2026-12-23)

## What MoSim's docs ask for

From docs.mosimulator.com, read 2026-12-22:

- **Tree:** the robot, then one object per subsystem, each with a `Model` child. A stage that rides on another is its child (Elevator Mechanisms, "Cascade").
- **Joints:** the object's own rotation and position should read 0 at rest. Where they can't, use an offset parent (Generic Joints). That is what `<name>_pivot` is.
- **Axes:** X for turning, Y for sliding, and Y for turrets.
- **Units in scripts:** degrees and inches, so `MECHANISMS.md` uses those.
- **Size:** under 1 million triangles. Repeated parts should share a mesh.
- **Format:** they use FBX from Blender.
- Their public project pins Unity 2023.2.22f1 and URP 16.0.6, and has no glTF importer.

## Choices

- **Binary FBX,** written directly, so nobody needs Blender. We tried Collada (.dae) first: positions and joints were right, but the whole robot was magenta. URP's material importer only handles .fbx, .obj, .blend and a few others, so Collada materials stay on the old Standard shader. FBX is also smaller: 4.2 MB instead of 14.9 MB.
- **Colors are written as linear light.** MoSim's project uses linear color, and there the importer reads FBX colors as linear. Plain sRGB values came out washed out (`373737` showed as `808080`). A project set to gamma color would show them too dark.
- **Mirroring:** Unity negates X when it reads the file, for FBX as for Collada.
- **Direction:** Unity is left-handed, so a right-handed turn about an axis is Unity's turn about the opposite axis. Positive is the way with more room to move from the exported pose.
- **Parts under 30 mm** are joined into one `small_parts` object per mechanism, to save draw calls. Screws, nuts and washers are left out by cad2ascope's starter settings.
- **Each part's origin is its middle,** so a wheel turns about its own center.

- **Weights** come from the CAD unless `--robot-mass` gives the real one. Then the missing mass goes into the parts with no material, by their volume, the same way cad2yaps does it. If there are no such parts, or the robot is lighter than its CAD, every weight changes by the same percentage. Centers of mass don't move. The `.fbx` is the same either way.
- **cad2ascope's warnings** sometimes name files that only its own command writes, such as preview images. `convert.py` rewords those. Check `REWORDED` there when the pin changes.

## Checked

- The tests read the `.fbx` back with a separate reader and move each kind of joint: turning, sliding, a turret, and one riding on another. Every part lands where the CAD's own motion puts it.
- **The 1076 Demo Robot** (586 links, 12 mechanisms): 299,558 triangles, 229 parts sharing 141 meshes, 4.2 MB, 10 seconds. Every mechanism's extents match cad2ascope's own model to 0.001 mm. Posed in Blender with the arm up, the elevator out and the wrist turned, everything stays attached.

- **In MoSim's project** (MoSimulator-Public at 320efff, Unity 2023.2.22f1), with `tests/unity/ModelCheck.cs`:
  - All 268 objects arrive with the right names and parents, at scale 1, within 0.001 mm of the file.
  - Every mechanism starts at position 0 and rotation 0.
  - All 457 material slots use `Universal Render Pipeline/Lit` and show the CAD's colors. See-through parts stay see-through.
  - All 12 mechanisms work on physics joints set up the way the Generic Joints page describes, driven together partway into their limits. Each reached its target within 0.03 degrees or 0.01 inch, and stayed within 0.3 mm of its axis. The motor signs are the ones their `GenericJoint` uses, so positive targets go the way `MECHANISMS.md` says.
  - Unity shows 295 fewer triangles than the file holds. Those have no area, and Unity drops them.
- **FIRST's 2026 Kitbot** (2026-12-23, with `ascope_origin` added): Onshape's export misplaces its six wheels and its gearboxes. cad2ascope 0.7.2 puts them back. The model went from 0.46 m below the floor to 3 mm below it, and from 1.29 m wide to 0.84 m. In Unity 2023.2.22f1, all 244 objects of the repaired model match the file.
- **The Kitbot's weight:** its CAD adds up to only 5.9 kg (13 lb), because the bumpers, battery, motors and most plates have no material. With `--robot-mass 50`, the weights add up to 50 kg.
- **From cad2ascope 0.7.0 to 0.7.2:** the test robot, the Demo Robot and FIRST's 2025 Kitbot convert to exactly the same `.fbx`.

## Not checked yet

- How a robot drives in MoSim with weights shared out by `--robot-mass`.
- Their own `GenericJoint` component in Play mode. Our test drove Unity's joints directly, with gravity off and made-up weights.
- Their collider and roller tools on our parts, a finished robot with their drivetrain, and frame rate in the game.
