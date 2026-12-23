# SPDX-License-Identifier: GPL-3.0-or-later
"""The web page's Python, in desktop Python and, against a built site, under Pyodide in Node.

Set CAD2MOSIM_MOD_SITE to a site built by scripts/build-web.py to run the Pyodide test. Without it, that test skips.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import zipfile
from pathlib import Path

import pytest
from cad2ascope.export import load_export
from cad2ascope.inspect_cmd import init_text
from fbx_reader import everything
from sample_robot import write

from cad2mosim_mod import web

ROOT = Path(__file__).resolve().parent.parent
SHOWN = ("name", "mate", "parent", "motion", "axis", "limits")


@pytest.fixture
def sample(tmp_path):
    return write(tmp_path / "sample.zip")


@pytest.fixture(autouse=True)
def work(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "_work", tmp_path / "work")
    return tmp_path / "work"


def build(path, **options):
    return json.loads(web.build(str(path), json.dumps(options)))


def contents(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_the_zip_holds_the_model_and_the_directions(sample, work):
    made = build(sample, name="Our Robot 2027!", triangles=50_000)
    files = contents(work / "model.zip")
    assert (made["name"], made["zip_name"]) == ("Our_Robot_2027", "Our_Robot_2027-mosim-mod.zip")
    names = ("Our_Robot_2027.fbx", "MECHANISMS.md", "mechanisms.json", "README.txt")
    assert set(files) == {f"Our_Robot_2027/{n}" for n in names}  # model files and words only: no Unity scripts
    assert "Copy Our_Robot_2027.fbx" in files["Our_Robot_2027/README.txt"].decode()
    assert web.drawing().startswith(b"\x89PNG")


def test_the_joints_shown_first_are_the_ones_in_the_model(sample):
    found = json.loads(web.inspect(str(sample)))
    made = build(sample)
    assert len(found["mechanisms"]) == 4
    assert [[m[k] for k in SHOWN] for m in found["mechanisms"]] == [[m[k] for k in SHOWN] for m in made["mechanisms"]]
    assert found["still"] == [] and not [m["fix"] for m in found["mechanisms"] if m["fix"]]


@pytest.mark.parametrize("limits, words", [(None, "no limits"), ((0, 0), "the same"), ((0.2, 1.2), "outside")])
def test_a_joint_with_bad_limits_says_what_to_fix(tmp_path, limits, words):
    found = json.loads(web.inspect(str(write(tmp_path / "bad.zip", lift_limits=limits))))
    fixes = {m["mate"]: m["fix"] for m in found["mechanisms"] if m["fix"]}
    assert list(fixes) == ["j_elevator"] and words in fixes["j_elevator"]


def test_a_config_chooses_what_moves(sample):
    with load_export(sample) as export:
        text = init_text(export.robot)
    for name in ("flap", "turret", "elevator"):
        text = re.sub(rf"(?m)^  (j_)?{name}: .*\n", "", text)
    found = json.loads(web.inspect(str(sample), text))
    assert [m["name"] for m in found["mechanisms"]] == ["arm"]
    assert set(found["still"]) == {"j_elevator", "j_flap", "j_turret"}


def test_problems_come_back_as_messages(tmp_path, sample):
    not_a_zip = tmp_path / "notes.zip"
    not_a_zip.write_text("hello", encoding="utf-8")
    for answer in (json.loads(web.inspect(str(not_a_zip))), build(not_a_zip)):
        assert "not a readable zip" in answer["error"] and answer["fatal"] is False
    assert "letter or number" in build(sample, name="!!!")["error"]
    assert "between" in build(sample, triangles=5)["error"]


def test_the_page_has_everything_its_script_uses():
    page = ROOT / "web"
    html = (page / "index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'\$\("([a-z0-9-]+)"\)', (page / "app.js").read_text(encoding="utf-8")))
    assert ids and not [i for i in ids if f'id="{i}"' not in html]


def test_pyodide_builds_the_same_model(sample, tmp_path, work):
    site = os.environ.get("CAD2MOSIM_MOD_SITE")
    if not site:
        pytest.skip("CAD2MOSIM_MOD_SITE does not name a built site")
    site = Path(site).resolve()
    look = "".join((site / css).read_text(encoding="utf-8") for css in ("theme.css", "tokens.css"))
    used = set(re.findall(r'url\("([^"]+)"\)', look))
    assert "tokens.css" in used and any(f.startswith("fonts/") for f in used)
    assert not [f for f in used if not (site / f).is_file()]
    found, made = json.loads(web.inspect(str(sample))), build(sample, name="Bot")
    out, picture = tmp_path / "browser.zip", tmp_path / "browser.png"
    done = subprocess.run(
        ["node", ROOT / "tests/pyodide_runner.mjs", site, sample, "Bot", out, picture],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    seen = json.loads(done.stdout)
    assert (seen["found"], seen["result"]) == (found, made)
    assert "Making the model" in seen["stages"]
    browser, desktop = contents(out), contents(work / "model.zip")
    assert everything(browser.pop("Bot/Bot.fbx")) == everything(desktop.pop("Bot/Bot.fbx"))
    assert browser == desktop
    assert picture.read_bytes() == web.drawing()
