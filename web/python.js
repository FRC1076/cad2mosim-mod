// SPDX-License-Identifier: GPL-3.0-or-later
// Starts Python (Pyodide) with cad2ascope and cad2mosim-mod in it. The page's worker (worker.js) and the test in Node
// (tests/pyodide_runner.mjs) both use this, so the test checks what the page runs.
//
// loadPyodide, indexURL: from Pyodide.  info: site-info.json.  read(path): a site file's bytes.  stage(text): progress.
export async function startPython({ loadPyodide, indexURL, info, read, stage }) {
  const py = await loadPyodide({ indexURL });
  stage("Loading the math libraries");
  await py.loadPackage(info.pyodide_packages, { messageCallback: () => {} });
  stage("Loading cad2ascope and cad2mosim-mod");
  // Unpacked onto sys.path rather than installed: the wheels ask for Python 3.12, and Pyodide is newer.
  for (const path of Object.values(info.wheels)) {
    py.unpackArchive(await read(path), "wheel", { extractDir: "/lib/wheels" });
  }
  py.runPython("import sys; sys.path.insert(0, '/lib/wheels')");
  py.FS.mkdirTree("/work/in");
  return py;
}

// Runs one request: "inspect" or "build". Returns what cad2mosim_mod.web returns, plus the zip's and the picture's bytes
// after a build. An answer with an error has only {error, fatal}.
export function run(py, { cmd, zipName, zip, config, options }, stage) {
  const web = py.pyimport("cad2mosim_mod.web");
  const path = "/work/in/" + (zipName.replace(/[^A-Za-z0-9 ._()-]/g, "_") || "export.zip");
  const bytes = (proxy) => {
    const data = proxy.toJs();
    proxy.destroy();
    return data;
  };
  try {
    py.FS.writeFile(path, zip);
    if (cmd === "inspect") return JSON.parse(web.inspect(path, config || ""));
    const result = JSON.parse(web.build(path, JSON.stringify(options), stage));
    return result.error ? result : { ...result, zip: bytes(web.download()), picture: bytes(web.drawing()) };
  } finally {
    if (py.FS.analyzePath(path).exists) py.FS.unlink(path);
    web.destroy();
  }
}
