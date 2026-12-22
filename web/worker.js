// SPDX-License-Identifier: GPL-3.0-or-later
// The page's worker: Python runs here, so the page doesn't freeze while it works.
//
// In:  {id, cmd: "load"}  or  {id, cmd: "inspect", zipName, zip, config}  or  {id, cmd: "build", zipName, zip, options}
// Out: {id, type: "stage", text}, then {id, type: "done", result}  or  {id, type: "error", message, fatal}
// After a fatal error the page must throw this worker away and start a new one.
import { run, startPython } from "./python.js";

const site = new URL("./", import.meta.url).href;
let starting = null;
let tell = () => {}; // progress goes to the newest request, even if an earlier one started Python

async function read(path) {
  const r = await fetch(site + path);
  if (!r.ok) throw new Error(`Could not download ${path} (HTTP ${r.status}). Check the network, then reload the page.`);
  return new Uint8Array(await r.arrayBuffer());
}

async function start() {
  const stage = (text) => tell(text);
  stage("Loading Python");
  const info = JSON.parse(new TextDecoder().decode(await read("site-info.json")));
  const indexURL = site + "pyodide/";
  const { loadPyodide } = await import(indexURL + "pyodide.mjs");
  return startPython({ loadPyodide, indexURL, info, read, stage });
}

onmessage = async ({ data: msg }) => {
  const stage = (text) => postMessage({ id: msg.id, type: "stage", text });
  tell = stage;
  let py = null;
  try {
    starting = starting || start();
    py = await starting;
    if (msg.cmd === "load") return postMessage({ id: msg.id, type: "done" });
    const result = run(py, { ...msg, zip: new Uint8Array(msg.zip) }, stage);
    if (result.error) return postMessage({ id: msg.id, type: "error", message: result.error, fatal: result.fatal });
    postMessage({ id: msg.id, type: "done", result }, result.zip ? [result.zip.buffer] : []);
  } catch (e) {
    if (!py) starting = null; // Python never started: the next request tries again
    const text = String((e && e.message) || e);
    const full = /out of memory|Aborted\(|memory access out of bounds|RangeError/i.test(text);
    postMessage({
      id: msg.id,
      type: "error",
      message: full ? "The browser ran out of memory. Export again with Coarse chosen in Onshape's export window, close other tabs and try again." : text,
      fatal: true,
    });
  }
};
