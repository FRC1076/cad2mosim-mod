# SPDX-License-Identifier: GPL-3.0-or-later
"""Put the web page together in a folder that any static host can serve.

The site is web/, a sample robot, this repo's own wheel, and what comes from cad2ascope at the tag pinned in
pyproject.toml: the look that the cad2 tools share (theme.css, tokens.css and fonts/), its wheels and its copy of Pyodide.

Usage: uv run python scripts/build-web.py [--out _site] [--fs-wheel <fast_simplification...wasm32.whl>] [--fs-dir <folder>]

Without --fs-wheel, cad2ascope's script compiles that wheel, which takes a few minutes and needs a C++ toolchain.
With --fs-dir, it keeps the compiled wheel in that folder and uses it the next time. Empty the folder when the cad2ascope
pin changes.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOOK = ("theme.css", "tokens.css")  # theme.css loads tokens.css, which loads the fonts
LICENSES = """\
This site contains:

cad2mosim-mod: GPL-3.0-or-later. Source: https://github.com/FRC1076/cad2mosim-mod. The full text follows.
cad2ascope, theme.css, tokens.css, cover.svg and count.js: BSD 3-Clause, Copyright (c) 2026, The Pioneer Robotics Developers. https://github.com/FRC1076/cad2ascope
cad2yaps (part of cad2mosim_mod/mass.py, with its license): BSD 3-Clause, Copyright (c) 2026, The Pioneer Robotics Developers. https://github.com/FRC1076/cad2yaps
Pyodide: Mozilla Public License 2.0, https://github.com/pyodide/pyodide/blob/main/LICENSE
trimesh and fast-simplification: MIT License
The fonts Lexend and Prompt: SIL Open Font License 1.1, in fonts/
numpy, scipy, PyYAML, jsonschema, Jinja2 and the other Python packages: their licenses are inside their wheels

"""


def run(*args: str | Path, cwd: Path = ROOT) -> str:
    return subprocess.run([str(a) for a in args], cwd=cwd, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def cad2ascope_site(work: Path, fs_wheel: Path | None, fs_dir: Path | None) -> Path:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    (pin,) = [d for d in project["project"]["dependencies"] if d.startswith("cad2ascope")]
    url, tag = re.fullmatch(r"cad2ascope @ git\+(https://.+)@(v[\d.]+)", pin).groups()
    source, site = work / "cad2ascope", work / "ascope-site"
    run("git", "clone", "--quiet", "--depth", "1", "--branch", tag, url, source)
    if fs_wheel is None and fs_dir:
        fs_wheel = next(fs_dir.glob("fast_simplification-*.whl"), None)
    if fs_wheel is None:
        built = run("bash", "scripts/build-pyodide-wheel.sh", fs_dir or work / "fs", cwd=source)
        fs_wheel = Path(built.splitlines()[-1])
    run("uv", "run", "--locked", "python", "scripts/build-web.py", "--fs-wheel", fs_wheel, "--out", site, cwd=source)
    look = source / "src" / "cad2ascope" / "app_static"
    for name in LOOK:
        shutil.copy(look / name, site / name)
    shutil.copytree(look / "fonts", site / "fonts")
    return site


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "_site")
    ap.add_argument("--fs-wheel", type=Path, help="a fast-simplification wheel already compiled for this Pyodide")
    ap.add_argument("--fs-dir", type=Path, help="a folder to keep the compiled wheel in, and to use it from")
    args = ap.parse_args()
    out, fs_wheel = args.out.resolve(), args.fs_wheel and args.fs_wheel.resolve()
    if out.exists() and not (out / "site-info.json").is_file():
        raise SystemExit(f"{out} exists and is not a site this script made. Choose another --out.")

    with tempfile.TemporaryDirectory() as tmp:
        ascope = cad2ascope_site(Path(tmp), fs_wheel, args.fs_dir and args.fs_dir.resolve())
        shutil.rmtree(out, ignore_errors=True)
        shutil.copytree(ROOT / "web", out)
        for name in LOOK:
            shutil.copy(ascope / name, out / name)
        for name in ("wheels", "pyodide", "fonts"):
            shutil.copytree(ascope / name, out / name)
        info = json.loads((ascope / "site-info.json").read_text(encoding="utf-8"))
    run("uv", "build", "--quiet", "--wheel", "--out-dir", out / "wheels")
    (wheel,) = (out / "wheels").glob("cad2mosim_mod-*.whl")
    (out / "wheels" / ".gitignore").unlink(missing_ok=True)  # uv build adds one
    run(sys.executable, "tests/sample_robot.py", out / "sample.zip")
    (out / "licenses.txt").write_text(LICENSES + (ROOT / "LICENSE").read_text(encoding="utf-8"), encoding="utf-8")
    site_info = {
        "cad2mosim-mod": wheel.name.split("-")[1],
        "commit": run("git", "rev-parse", "--short", "HEAD"),
        "cad2ascope": info["cad2ascope"],
        "pyodide_packages": info["pyodide_packages"],
        "wheels": info["wheels"] | {"cad2mosim_mod": f"wheels/{wheel.name}"},
    }
    (out / "site-info.json").write_text(json.dumps(site_info, indent=2) + "\n", encoding="utf-8", newline="\n")
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"Wrote {out} ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
