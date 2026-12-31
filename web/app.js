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
let sample = false; // whether it is the sample robot
const count = (what, ...about) => window.cad2Count?.[what](...about); // count.js
let configText = "";
let looked = false; // whether the table shows the export that is chosen now
let unread = ""; // which file to change, when the ones chosen now could not be read
let look = 0; // the newest look at an export; older answers are ignored
let busy = false;
let robot = ""; // the joints of the export looked at last, to tell a new export of one robot from another robot
let settled = ""; // the weight the last model was built with
let urls = []; // the last result's files, freed before the next one

function showError(error) {
  $("error-text").textContent = error.message;
  $("error").hidden = false;
  $("error").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

// A file that can't be read is explained under the box it was chosen in. An export problem can also come from the
// config, so the box is the one that changed last.
function showFileError(error, box) {
  if ($("file-error").previousElementSibling !== box) box.after($("file-error"));
  $("file-error").textContent = error.message;
  box.querySelector("input").setAttribute("aria-invalid", "true");
  $("file-error").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function clearFileError() {
  $("file-error").textContent = "";
  for (const id of ["zip-file", "config-file"]) $(id).removeAttribute("aria-invalid");
}

const bytes = (file) => file.arrayBuffer().catch(() => {
  throw new Error(`${file.name} can't be opened. It may be a folder, or it was moved or changed. Choose the zip you downloaded from Onshape.`);
});

function refresh() {
  $("build").disabled = busy || !looked;
  $("build-hint").textContent = unread ? `Choose another ${unread} first.` : exportFile ? "Reading the export first." : "Choose an export zip first.";
}

const number = (v) => String(v).replace("-", "−");

// Copies, such as j_wheel, j_wheel_1 and j_wheel_2, share a row when everything about them is the same.
function rows(mechanisms) {
  const byKey = new Map();
  for (const m of mechanisms) {
    const key = JSON.stringify([m.name.replace(/_\d+$/, ""), m.parent, m.motion, m.axis, m.limits, !!m.fix, m.mass_lb?.toFixed(1)]);
    if (!byKey.has(key)) byKey.set(key, []);
    byKey.get(key).push(m);
  }
  return [...byKey.values()];
}

// A finished model's objects have a weight, shown under the name so that the table stays narrow. Drive has a row then too.
const weight = (lb, each = "") => el("small", { className: "weight", textContent: `${lb.toFixed(1)} lb${each}` });

function table(mechanisms, driveLb = null) {
  const body = rows(mechanisms).flatMap((copies) => {
    const [m] = copies;
    const unit = m.motion === "slides" ? " in" : "°";
    const names = el("th", { scope: "row" });
    copies.forEach((c, i) => names.append(i ? ", " : "", el("code", { textContent: c.name })));
    if (m.mass_lb !== undefined) names.append(weight(m.mass_lb, copies.length > 1 ? " each" : ""));
    const fixes = copies.map((c) => c.fix).filter(Boolean);
    return [
      el("tr", { className: fixes.length ? "has-fix" : "" }, names,
        el("td", {}, el("code", { textContent: m.parent })),
        el("td", { textContent: m.motion === "slides" ? `Slides along ${m.axis}` : `Turns about ${m.axis}` }),
        el("td", { textContent: m.limits ? `${number(m.limits[0])} to ${number(m.limits[1])}${unit}` : "None set" })),
      ...fixes.map((fix) => el("tr", { className: "fix" }, el("td", { colSpan: 4, textContent: fix }))),
    ];
  });
  if (driveLb !== null) {
    body.unshift(el("tr", {}, el("th", { scope: "row" }, el("code", { textContent: "Drive" }), weight(driveLb)), el("td"), el("td", { textContent: "Doesn't move" }), el("td")));
  }
  const head = [driveLb === null ? "Object" : "Object and weight", "Rides on", "Motion", "Limits"].map((h) => el("th", { scope: "col", textContent: h }));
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

async function lookAtExport(box) {
  const mine = ++look;
  looked = false;
  unread = "";
  clearFileError();
  $("error").hidden = $("joints").hidden = true;
  $("config-clear").hidden = !configText;
  $("inspect-status").hidden = false;
  $("inspect-status").textContent = "Your robot's joints will be listed here.";
  refresh();
  if (!exportFile) return;
  try {
    const zip = await bytes(exportFile);
    const found = await ask("inspect", { zip, zipName: exportFile.name, config: configText }, (text) => {
      if (mine === look) $("inspect-status").textContent = `${text}. The first time takes a little while.`;
    });
    if (mine !== look) return;
    showJoints(found);
    const joints = JSON.stringify(found.mechanisms.map((m) => m.mate));
    if (robot && joints !== robot && $("mass").value === settled) $("mass").value = ""; // it was the last robot's weight
    robot = joints;
    looked = true;
    count("listed");
    $("joints").hidden = false;
    $("inspect-status").hidden = true;
  } catch (e) {
    if (mine !== look) return;
    unread = box === $("drop") ? "export zip" : "config";
    $("inspect-status").textContent = "The joints could not be read.";
    showFileError(e, box);
    count("unreadable", e.message);
  } finally {
    refresh();
  }
}

async function build() {
  $("error").hidden = true;
  count("started", sample);
  let timer = null;
  try {
    if (!$("triangles").value || !$("triangles").validity.valid) throw new Error("The number of triangles must be a whole number from 10,000 to 1,000,000.");
    const mass = $("mass").value.trim();
    if (!$("mass").validity.valid || (mass && !(Number(mass) > 0))) throw new Error("The robot's weight must be a number above 0. Leave it empty to use the CAD's.");
    settled = $("mass").value;
    const options = {
      config: configText, name: $("name").value, triangles: Number($("triangles").value),
      robot_mass: mass ? Number(mass) * Number($("mass-unit").value) : null,
    };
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
    const zip = await bytes(exportFile);
    showResult(await ask("build", { zip, zipName: exportFile.name, options }, (text) => ($("stage").textContent = text)));
    count("finished", sample, (Date.now() - start) / 1000, exportFile.size);
  } catch (e) {
    $("build").hidden = false;
    $("back").hidden = !urls.length; // the last result is still there
    showError(e);
    count("failed", e.message);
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
    made.mass_note || `Its CAD weight is ${made.mass_lb} lb.`,
    `The model file holds no weights. Each object's weight is in ${n ? "the table below, and in " : ""}MECHANISMS.md and mechanisms.json in the download.`,
  ].map((textContent) => el("li", { textContent })),
  ...[...made.moved_back, made.light_note].filter(Boolean).map((textContent) => el("li", { textContent, className: "warn" })));
  $("download").href = url(made.zip, "application/zip");
  $("download").download = made.zip_name;
  $("picture").src = url(made.picture, "image/png");
  $("picture").alt = `${made.name}, as exported`;
  $("model-file").textContent = `${made.name}.fbx`;
  $("made").replaceChildren(n ? table(made.mechanisms, made.drive_lb) : "");
  $("light-box").hidden = !made.weightless.length;
  $("light-title").textContent = `Parts that weigh almost nothing in the export (${made.weightless.length})`;
  $("light").replaceChildren(...made.weightless.map((textContent) => el("li", { textContent })));
  $("notes-box").hidden = !made.notes.length;
  $("notes-title").textContent = `Notes about the CAD (${made.notes.length})`;
  $("notes").replaceChildren(...made.notes.map((textContent) => el("li", { textContent })));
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

function choose(file, isSample = false) {
  exportFile = file;
  sample = isSample;
  if (file) count("file");
  $("name").value = file ? file.name.replace(/\.zip$/i, "").slice(0, 60) : "";
  $("drop").classList.toggle("has-file", !!file);
  $("drop-text").textContent = file ? `${file.name}, ${Math.max(0.1, file.size / 1e6).toFixed(1)} MB` : "Drop the export zip here, or choose it";
  lookAtExport($("drop"));
}
$("zip-file").onclick = (e) => (e.target.value = ""); // so that choosing a fixed file with the same name counts
$("zip-file").onchange = (e) => choose(e.target.files[0] || null);
$("sample").onclick = async () => {
  try {
    const r = await fetch("sample.zip");
    if (!r.ok) throw new Error("The sample robot could not be downloaded. Check the network, then try again.");
    $("zip-file").value = "";
    choose(new File([await r.blob()], "sample.zip"), true);
  } catch (e) {
    showFileError(e, $("drop"));
  }
};
for (const [type, over] of [["dragenter", true], ["dragover", true], ["dragleave", false], ["drop", false]]) {
  $("drop").addEventListener(type, () => $("drop").classList.toggle("over", over));
}
$("config-file").onchange = async (e) => {
  configText = e.target.files[0] ? await e.target.files[0].text() : "";
  lookAtExport($("config-field"));
};
$("config-clear").onclick = () => {
  $("config-file").value = "";
  configText = "";
  lookAtExport($("drop"));
};
$("build").onclick = build;
$("download").addEventListener("click", () => count("used", "model"));
for (const a of document.querySelectorAll('#result a[href*="mosimulator.com"]')) a.addEventListener("click", () => count("used", "guide"));
for (const a of document.querySelectorAll('nav a:not([href="https://cad2tools.org"])')) a.addEventListener("click", () => count("used", "other-tool"));

fetch("site-info.json").then((r) => r.json()).then((info) => {
  $("version").textContent = `cad2mosim-mod ${info["cad2mosim-mod"]} (${info.commit}).`;
}).catch(() => {});
ask("load").catch(() => {}); // start downloading while the person finds their file; a failure shows up when they build
