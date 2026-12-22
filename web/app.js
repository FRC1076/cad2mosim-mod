// SPDX-License-Identifier: GPL-3.0-or-later
// The page itself. The work is in worker.js, so the page stays responsive.
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...children) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...children);
  return e;
};

// ---- the worker ----
let worker = null;
let lastId = 0;
const waiting = new Map();

function startWorker() {
  worker = new Worker(new URL("worker.js", import.meta.url), { type: "module" });
  worker.onmessage = ({ data: msg }) => {
    const job = waiting.get(msg.id);
    if (!job) return;
    if (msg.type === "stage") return job.stage(msg.text);
    waiting.delete(msg.id);
    if (msg.type === "done") return job.resolve(msg.result);
    if (msg.fatal) stopWorker(msg.message); // Python can't be trusted any more; the next request starts a new one
    job.reject(new Error(msg.message));
  };
  worker.onerror = (e) => stopWorker(e.message || "This browser could not start the builder. Try a current Chrome, Edge, Firefox or Safari.");
}

function stopWorker(why) {
  if (worker) worker.terminate();
  worker = null;
  for (const job of waiting.values()) job.reject(new Error(why));
  waiting.clear();
}

function ask(cmd, fields = {}, stage = () => {}) {
  if (!worker) startWorker();
  const id = ++lastId;
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject, stage });
    worker.postMessage({ id, cmd, ...fields });
  });
}

// ---- the page ----
let exportFile = null;
let configText = "";
let looked = false; // whether the table shows the export that is chosen now
let unread = false; // whether that export could not be read
let look = 0; // the newest look at an export; older answers are ignored
let busy = false;
let urls = []; // the last result's files, freed before the next one

function showError(error) {
  $("error-text").textContent = error.message;
  $("error").hidden = false;
  $("error").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function refresh() {
  $("build").disabled = busy || !looked;
  $("build-hint").textContent = unread ? "Choose another export zip first." : exportFile ? "Reading the export first." : "Choose an export zip first.";
}

const number = (v) => String(v).replace("-", "−");

// Copies, such as j_wheel, j_wheel_1 and j_wheel_2, share a row when everything about them is the same.
function rows(mechanisms) {
  const byKey = new Map();
  for (const m of mechanisms) {
    const key = JSON.stringify([m.name.replace(/_\d+$/, ""), m.parent, m.motion, m.axis, m.limits, !!m.fix]);
    if (!byKey.has(key)) byKey.set(key, []);
    byKey.get(key).push(m);
  }
  return [...byKey.values()];
}

function table(mechanisms) {
  const body = rows(mechanisms).flatMap((copies) => {
    const [m] = copies;
    const unit = m.motion === "slides" ? " in" : "°";
    const names = el("th", { scope: "row" });
    copies.forEach((c, i) => names.append(i ? ", " : "", el("code", { textContent: c.name })));
    const fixes = copies.map((c) => c.fix).filter(Boolean);
    return [
      el("tr", { className: fixes.length ? "has-fix" : "" }, names,
        el("td", {}, el("code", { textContent: m.parent })),
        el("td", { textContent: m.motion === "slides" ? `Slides along ${m.axis}` : `Turns about ${m.axis}` }),
        el("td", { textContent: m.limits ? `${number(m.limits[0])} to ${number(m.limits[1])}${unit}` : "None set" })),
      ...fixes.map((fix) => el("tr", { className: "fix" }, el("td", { colSpan: 4, textContent: fix }))),
    ];
  });
  const head = ["Object", "Rides on", "Motion", "Limits"].map((h) => el("th", { scope: "col", textContent: h }));
  return el("div", { className: "table" }, el("table", { className: "joints" }, el("thead", {}, el("tr", {}, ...head)), el("tbody", {}, ...body)));
}

function showJoints({ mechanisms, still }) {
  const parts = [mechanisms.length ? table(mechanisms) : el("p", { textContent: "Nothing moves in this export. To make a mate move, start its name with j_ in Onshape, such as j_arm, and export again." })];
  if (still.length) {
    const names = still.slice(0, 12).join(", ") + (still.length > 12 ? ` and ${still.length - 12} more` : "");
    const why = configText ? "the config doesn't list them" : "a joint's name must start with j_ and then have only letters, numbers and underscores";
    parts.push(el("p", { className: "mech-still", textContent: `These mates will stay still, because ${why}: ${names}.` }));
  }
  $("joints").replaceChildren(...parts);
}

async function lookAtExport() {
  const mine = ++look;
  looked = unread = false;
  $("error").hidden = $("joints").hidden = true;
  $("config-clear").hidden = !configText;
  $("inspect-status").hidden = false;
  $("inspect-status").textContent = "Your robot's joints will be listed here.";
  refresh();
  if (!exportFile) return;
  try {
    const zip = await exportFile.arrayBuffer();
    const found = await ask("inspect", { zip, zipName: exportFile.name, config: configText }, (text) => {
      if (mine === look) $("inspect-status").textContent = `${text}. The first time takes a little while.`;
    });
    if (mine !== look) return;
    showJoints(found);
    looked = true;
    $("joints").hidden = false;
    $("inspect-status").hidden = true;
  } catch (e) {
    if (mine !== look) return;
    unread = true;
    $("inspect-status").textContent = "The joints could not be read.";
    showError(e);
  } finally {
    refresh();
  }
}

async function build() {
  $("error").hidden = true;
  let timer = null;
  try {
    if (!$("triangles").value || !$("triangles").validity.valid) throw new Error("The number of triangles must be a whole number from 10,000 to 1,000,000.");
    const options = { config: configText, name: $("name").value, triangles: Number($("triangles").value) };
    busy = true;
    $("inputs").inert = true;
    refresh();
    $("stage").textContent = "Starting";
    $("elapsed").textContent = "A full robot can take a minute or two.";
    $("build").hidden = $("back").hidden = true;
    $("progress").hidden = false;
    $("progress").scrollIntoView({ behavior: "smooth", block: "nearest" });
    const start = Date.now();
    timer = setInterval(() => ($("elapsed").textContent = `${Math.round((Date.now() - start) / 1000)} s. A full robot can take a minute or two.`), 1000);
    const zip = await exportFile.arrayBuffer();
    showResult(await ask("build", { zip, zipName: exportFile.name, options }, (text) => ($("stage").textContent = text)));
  } catch (e) {
    $("build").hidden = false;
    $("back").hidden = !urls.length; // the last result is still there
    showError(e);
  } finally {
    clearInterval(timer);
    busy = false;
    $("inputs").inert = false;
    $("progress").hidden = true;
    refresh();
  }
}

function url(data, type) {
  urls.push(URL.createObjectURL(new Blob([data], { type })));
  return urls.at(-1);
}

function showResult(made) {
  urls.forEach((u) => URL.revokeObjectURL(u));
  urls = [];
  const n = made.mechanisms.length;
  $("result-title").textContent = `${made.name} is ready`;
  $("facts").replaceChildren(...[
    n ? `It has ${n} ${n === 1 ? "joint" : "joints"} to set up.` : "Nothing on it moves.",
    `${made.parts.toLocaleString("en-US")} objects, ${made.triangles.toLocaleString("en-US")} triangles, ${Math.max(0.1, made.zip.length / 1e6).toFixed(1)} MB.`,
    `Its CAD weight is ${made.mass_lb} lb. Parts with no material in Onshape count for almost nothing.`,
  ].map((textContent) => el("li", { textContent })));
  $("download").href = url(made.zip, "application/zip");
  $("download").download = made.zip_name;
  $("picture").src = url(made.picture, "image/png");
  $("picture").alt = `${made.name}, as exported`;
  $("model-file").textContent = `${made.name}.fbx`;
  $("made").replaceChildren(n ? table(made.mechanisms) : "");
  $("notes-box").hidden = !made.warnings.length;
  $("notes-title").textContent = `Notes about the CAD (${made.warnings.length})`;
  $("notes").replaceChildren(...made.warnings.map((textContent) => el("li", { textContent })));
  show("result");
  $("result-title").focus({ preventScroll: true });
}

// The page shows either the steps or the finished model. Going back keeps every choice.
function show(what) {
  const done = what === "result";
  $("result").hidden = !done;
  $("inputs").hidden = $("cover").hidden = $("build").hidden = done;
  window.scrollTo(0, 0);
}
$("again").onclick = () => {
  show("inputs");
  $("back").hidden = false;
  $("back").focus({ preventScroll: true });
};
$("back").onclick = () => {
  show("result");
  $("result-title").focus({ preventScroll: true });
};

function choose(file) {
  exportFile = file;
  $("name").value = file ? file.name.replace(/\.zip$/i, "").slice(0, 60) : "";
  $("drop").classList.toggle("has-file", !!file);
  $("drop-text").textContent = file ? `${file.name}, ${Math.max(0.1, file.size / 1e6).toFixed(1)} MB` : "Drop the export zip here, or choose it";
  lookAtExport();
}
$("zip-file").onchange = (e) => choose(e.target.files[0] || null);
$("sample").onclick = async () => {
  try {
    const r = await fetch("sample.zip");
    if (!r.ok) throw new Error("The sample robot could not be downloaded. Check the network, then try again.");
    $("zip-file").value = "";
    choose(new File([await r.blob()], "sample.zip"));
  } catch (e) {
    showError(e);
  }
};
for (const [type, over] of [["dragenter", true], ["dragover", true], ["dragleave", false], ["drop", false]]) {
  $("drop").addEventListener(type, () => $("drop").classList.toggle("over", over));
}
$("config-file").onchange = async (e) => {
  configText = e.target.files[0] ? await e.target.files[0].text() : "";
  lookAtExport();
};
$("config-clear").onclick = () => {
  $("config-file").value = "";
  configText = "";
  lookAtExport();
};
$("build").onclick = build;

fetch("site-info.json").then((r) => r.json()).then((info) => {
  $("version").textContent = `cad2mosim-mod ${info["cad2mosim-mod"]} (${info.commit}).`;
}).catch(() => {});
ask("load").catch(() => {}); // start downloading while the person finds their file; a failure shows up when they build
