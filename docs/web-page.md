# The web page

The page does what the command does, inside the browser. Your CAD is never uploaded.

1. Drop the export zip on the page.
2. **Check what moves** shows each joint's name, axis and limits. If one is missing or wrong, fix it in Onshape and export again.
3. Name the robot, enter its real weight if you know it, and change the number of triangles if you need to.
4. Click **Build the model**. A full robot can take a minute or two. Keep the tab open.
5. Download the zip. It holds the `.fbx` model, `MECHANISMS.md`, `mechanisms.json` and a `README.txt` with the steps for MoSim's project.

If the page can't use your file, it says why under the file box. Choose another file there; you don't need to reload. The result names any subassembly that Onshape's export misplaced, and any parts that weigh almost nothing.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/), git, and a C++ compiler for the first build. Build the site from this repo:

```bash
uv run python scripts/build-web.py
```

The first build takes several minutes, because it compiles one library for the browser. To skip that next time, keep a copy of `_site/wheels/fast_simplification-….whl` and pass it with `--fs-wheel`. Then serve the site:

```bash
python3 -m http.server 8770 --bind 127.0.0.1 --directory _site
```

Open <http://localhost:8770>. Opening `index.html` as a file doesn't work, because browsers block Python that way.

## Publish it (maintainers)

GitHub Pages serves the site. A maintainer turns it on once, under **Settings > Pages > Source: GitHub Actions**. Then run **Actions > Web page > Run workflow** on `main`. It builds the site, tests it, and publishes it to `https://frc1076.github.io/cad2mosim-mod/`. Nothing is published until someone runs it. The repo behind https://mosim.cad2tools.org then picks up the new page by itself, usually within the day.

## Change it

- The look that the cad2 tools share, `theme.css`, `tokens.css` and `fonts/`, comes from cad2ascope at the tag pinned in `pyproject.toml`. What only this page needs is in `web/style.css`.
- `web/cover.svg` and `web/icon.svg` (the icon in browser tabs) are placeholder art, drawn by a program. A student's drawing can replace either one.
- `web/count.js` counts how the page gets used, only on mosim.cad2tools.org, and [cad2tools.org/privacy](https://cad2tools.org/privacy) lists everything it counts. Add new things there first. Never put a name from someone's CAD in an `id` or `class`, because Cloudflare's visit counter reports those.
- `web/app.js` is the page, and finds elements by `id`. `web/worker.js` and `web/python.js` run Python and never touch the page.
- `src/cad2mosim_mod/web.py` is what they call. It draws the picture with a private function of cad2ascope, `_turntable`, so run every test when the pin changes.
- To see a change without rebuilding, copy the changed file from `web/` into `_site/` and reload.
