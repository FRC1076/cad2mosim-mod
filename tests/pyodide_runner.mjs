// SPDX-License-Identifier: GPL-3.0-or-later
// Builds one robot from a finished site in Node, with the same code the page's worker runs (web/python.js).
//
// Usage: node tests/pyodide_runner.mjs <site folder> <export.zip> <robot name> <zip to write> <picture to write>
// Prints the result as JSON, without the file contents.
import { readFileSync, writeFileSync } from "node:fs";
import { basename, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [site, zipPath, name, out, pictureOut] = process.argv.slice(2);
const at = (path) => resolve(site, path);
const load = (path) => import(pathToFileURL(at(path)).href);
const read = async (path) => new Uint8Array(readFileSync(at(path)));
const { run, startPython } = await load("python.js");
const { loadPyodide } = await load("pyodide/pyodide.mjs");
const info = JSON.parse(readFileSync(at("site-info.json"), "utf8"));
const stages = [];
const stage = (text) => stages.push(text);
const py = await startPython({ loadPyodide, indexURL: at("pyodide") + "/", info, read, stage });
const zip = new Uint8Array(readFileSync(zipPath));
const zipName = basename(zipPath);
const found = run(py, { cmd: "inspect", zipName, zip }, stage);
const { zip: made, picture, ...result } = run(py, { cmd: "build", zipName, zip, options: { name } }, stage);
if (made) writeFileSync(out, made);
if (picture) writeFileSync(pictureOut, picture);
console.log(JSON.stringify({ found, result, stages }));
