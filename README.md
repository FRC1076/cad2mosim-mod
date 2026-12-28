# cad2mosim-mod

Turn an Onshape robot into a jointed 3D model for a [MoSimulator](https://mosimulator.com) robot mod.

It reads the zip Onshape exports and writes model files only: no Unity scripts, and no MoSim code. You bring the model into [MoSim's modding project](https://docs.mosimulator.com/modding/intro) and finish the robot there.

It does the parts of [model prep](https://docs.mosimulator.com/modding/getting-started/model-prep) and [robot setup](https://docs.mosimulator.com/modding/getting-started/initialsetup) that are the same work for every robot:

- reduces the CAD to about 300,000 triangles, with no Blender
- sorts the parts into `Drive` and one object per mechanism, each with a `Model` inside
- puts each mechanism's pivot on its joint, with the axis MoSim's docs ask for: X for arms, Y for elevators and turrets
- keeps mechanisms nested, so an elevator on an arm moves with the arm
- keeps parts separate, so MoSim's collider and roller tools can work on them, and lets repeated parts share one mesh
- lists every mechanism's axis, limits and weight in `MECHANISMS.md`

You still do these in MoSim's project: the drivetrain, colliders, rollers, game pieces, tuning, and the robot's C# script.

Status: **early.** See [docs/findings.md](docs/findings.md) for what has been checked. For MoSim Builder, the older and simpler tool, use [cad2mosim](https://github.com/FRC1076/cad2mosim).

## Use it

1. **Get the robot ready in Onshape.** It needs a mate connector named `ascope_origin` at the center of the frame, on the floor: X (red) to the front, Y (green) to the left, Z (blue) up. Every mate that moves needs a name starting with `j_`, such as `j_arm`, and limits if it has any.
2. **Export it.** Right-click the assembly's tab and choose **Export**. Pick **URDF**, geometry **GLTF** and resolution **Coarse**. Leave **Export rigid subassemblies as a single link** off.
3. **Convert it** on the web page, https://mosim.cad2tools.org (see [docs/web-page.md](docs/web-page.md)), or with this command. For the command, you need [uv](https://docs.astral.sh/uv/). From this folder:

   ```bash
   uv run cad2mosim-mod "export.zip" out/MyRobot --name MyRobot
   ```

| Option | What it does |
| --- | --- |
| `--name` | The robot's name in Unity |
| `--config` | This robot's cad2ascope config file, for example to leave parts out |
| `--triangles` | About how many triangles to allow. MoSim's docs say to stay under 1 million |
| `--robot-mass KG` | The robot's real mass in kilograms. Use it when parts have no material in Onshape, because those parts weigh almost nothing in the export. The missing mass goes into those parts, by their size. The `.fbx` holds no weights: `MECHANISMS.md` and `mechanisms.json` list each object's |

It writes three files:

- `MyRobot.fbx`: the model
- `MECHANISMS.md`: a table to keep open while you set up joints
- `mechanisms.json`: the same numbers, plus pivot positions and centers of mass

Some Onshape exports put whole subassemblies, such as wheels or a gearbox, in the wrong place. The converter moves them back and names them in a warning. You don't need to change anything in Onshape, but look at those parts in the finished model.

CAD weights are often far too low. The command names the parts that weigh almost nothing. Weigh the robot, with its battery and bumpers if the CAD has them, and pass `--robot-mass`. For pounds, divide by 2.205. If every part has a material, or the robot weighs less than its CAD, all the weights change by the same percentage instead. Centers of mass stay where the CAD puts them.

The weights are not in the model: `MyRobot.fbx` is the same file with or without `--robot-mass`. Read each object's weight from `MECHANISMS.md` or `mechanisms.json`.

## Bring it into MoSim's project

1. Make your modpack with **Tools > Modding > Create Modpack Folder**, as [their docs](https://docs.mosimulator.com/modding/getting-started/foldersetup) describe.
2. Copy `MyRobot.fbx` into your robot's folder, and wait for Unity to import it.
3. Open the empty robot prefab, drag the model in, right-click it and choose **Unpack Completely**.
4. For each row in `MECHANISMS.md`, add a `GenericJoint` to the object with that name. Never move its `_pivot` parent. The object starts at 0, which is the pose you exported, and moves on the axis in the table.
5. Carry on with colliders, rollers and the robot script from their docs.

The model holds your team's CAD. Don't commit it here. Publishing a mod shares it with everyone, and [MoSim's license](https://github.com/MoSimulator/MoSimulator-Public/blob/main/LICENSE) lets them use mods in promotion, so ask the team first.

## License

GPL-3.0, carried over from cad2mosim. The model files it writes are yours. cad2ascope is BSD-3, and so is the code in `mass.py` that came from [cad2yaps](https://github.com/FRC1076/cad2yaps).

## AI assistance

cad2mosim-mod was built by [FRC Team 1076 PiHi Samurai](https://github.com/FRC1076) using [Claude Code](https://claude.com/claude-code). It is released under a [GPL-3.0 license](LICENSE), and is free for any team to use. Please don't use cad2mosim-mod if you're uncomfortable using tools built with AI assistance.
