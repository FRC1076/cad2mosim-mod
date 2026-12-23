# CLAUDE.md: cad2mosim-mod

A converter from an Onshape export to a jointed model for a MoSimulator robot mod. It was forked from cad2mosim (which stays as it is, for MoSim Builder). Bill Van Loo, mentor of FRC Team 1076 PiHi Samurai, reviews everything.

Read `README.md`, then `docs/findings.md`, then `src/cad2mosim_mod/convert.py`.

## Hard rules

- **Model files only.** Never write or ship Unity scripts for users, and never copy, include or adapt anything from MoSimulator-Public or MoSimBuilder. MoSimulator-Public has a proprietary license: use it only to make robot mods, and never extract models from it. Work outside robot mods needs their written approval.
- `tests/unity/ModelCheck.cs` is a test. It uses only Unity's own API, and it must stay that way.
- **No team CAD in git:** no exports, `.fbx` files, Onshape URLs or document IDs.
- **Don't invent Unity or MoSim behavior.** Check it in their docs or a real Unity run, and record it in `docs/findings.md`.
- **Unity is pinned to 2023.2.22f1,** the version MoSim's project uses. Don't open their project in a newer one.
- cad2ascope is used from its pinned release. `convert.py` calls its Python functions, so run every test when the pin changes.
- Work on a branch and wait for Bill's review. Don't merge, tag, push or publish without being told to.

The web page is `web/`, `src/cad2mosim_mod/web.py` and `scripts/build-web.py`; read `docs/web-page.md` first. Its look, `theme.css`, `tokens.css` and `fonts/`, comes from cad2ascope's pinned release. Change it there, not here.

`uv run pytest` and `uv run ruff check .` must pass.
