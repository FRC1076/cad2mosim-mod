# Findings (2026-12-22)

## What MoSim's docs ask for

From docs.mosimulator.com, read 2026-12-22:

- **Tree:** the robot, then one object per subsystem, each with a `Model` child. A stage that rides on another is its child (Elevator Mechanisms, "Cascade").
- **Joints:** the object's own rotation and position should read 0 at rest. Where they can't, use an offset parent (Generic Joints). That is what `<name>_pivot` is.
- **Axes:** X for turning, Y for sliding, and Y for turrets.
- **Units in scripts:** degrees and inches, so `MECHANISMS.md` uses those.
- **Size:** under 1 million triangles. Repeated parts should share a mesh.
- **Format:** they use FBX from Blender, and call Collada "less performant". We haven't measured a difference.
- Their public project pins Unity 2023.2.22f1 and URP 16.0.6, and has no glTF importer.

## Choices

- **Collada (.dae),** because Unity opens it with no extra package, and cad2mosim already confirmed that Unity 2023.2.22f1 negates X in it.
- **Direction:** Unity is left-handed, so a right-handed turn about an axis is Unity's turn about the opposite axis. Positive is the way with more room to move from the exported pose.
- **Parts under 30 mm** are joined into one `small_parts` object per mechanism, to save draw calls. Screws, nuts and washers are left out by cad2ascope's starter settings.
- **Each part's origin is its middle,** so a wheel turns about its own center.

## Checked

- The tests read the `.dae` back with a separate reader and move each kind of joint: turning, sliding, a turret, and one riding on another. Every part lands where the CAD's own motion puts it.
- **The 1076 Demo Robot** (586 links, 12 mechanisms): 299,558 triangles, 229 parts sharing fewer meshes, 14.9 MB, 10 seconds. Every mechanism's extents match cad2ascope's own model to 0.001 mm. Posed in Blender with the arm up, the elevator out and the wrist turned, everything stays attached.

## Not checked yet

- **Importing it into MoSim's project.** Unity would not start on 2026-12-22 ("User token expired"). `tests/unity/ModelCheck.cs` is ready for this: it lists every object, pose and material after import, and takes pictures.
- Whether Unity gives the materials a URP shader in their project. In MoSimBuilder, Collada materials came in on the Standard shader, which draws magenta.
- Real `GenericJoint` motion, their collider and roller tools on our parts, and frame rate in the game.
