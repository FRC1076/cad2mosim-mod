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

- **Weights** come from the CAD unless `--robot-mass` gives the real one. Then the missing mass goes into the parts with no material, by their volume. If there are no such parts, or the robot is lighter than its CAD, every weight changes by the same percentage. Centers of mass don't move. The `.fbx` is the same either way.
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

- **The Demo Robot at 500,000 triangles, driven in MoSim's project** (2026-12-30, their Reefscape field, on an Apple M5 MacBook with cad2ascope 0.10.1):
  - All 225 objects arrive at scale 1, and all 12 mechanisms pass `tests/unity/ModelCheck.cs`. The file holds 499,747 triangles. Unity shows 862 fewer.
  - On their own swerve drivetrain and `GenericJoint` component, with box colliders, it drove forward, back and sideways and turned both ways. The arm, elevator and climber moved at the same time and reached their targets. Four runs agreed, with no errors. Private scripts set it up and pressed the keys; nobody drove it by hand.
  - **Frame rate:** 500,000 and 300,000 triangles run equally fast. These are averages of four runs each in Unity's editor, at 1920 by 1080:

    | | 500,000 | 300,000 |
    | --- | --- | --- |
    | Standing still | 124.5 fps | 125.2 fps |
    | Driving, arm moving | 117.2 fps | 117.0 fps |

    Runs of the same size differed by up to 11 fps. While driving, the slowest 1% of frames ran at about 20 fps at both sizes.
  - At 300,000, the arm's tube shows creases up close. At 500,000 it looks flat. The swerve modules look blocky at both.
  - The wheels sat about 24 mm into the carpet. About 7 mm comes from simplifying the wheels. The rest is the height of the drivetrain's wheels in our setup, not the model.

## Not checked yet

- How a robot drives in MoSim with weights shared out by `--robot-mass`.
- Their collider and roller tools on our parts.
- Frame rate on a slower computer, on Windows, with more than one robot, or in the finished game instead of Unity's editor.
