// Runs Pyodide (Python + SymPy compiled to WebAssembly) off the page's main thread.
// The maths engine is the SAME Python code as the desktop app (see mathpkg.json, built by scripts/build_web.py).
import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

let ready = null;

async function init() {
  post({ type: "status", text: "Loading Python…" });
  const pyodide = await loadPyodide();
  post({ type: "status", text: "Loading SymPy (first visit only, then cached)…" });
  await pyodide.loadPackage("sympy");
  post({ type: "status", text: "Loading the maths engine…" });
  const pkg = await (await fetch(new URL("./mathpkg.json", import.meta.url))).json();
  for (const [path, source] of Object.entries(pkg.files)) {
    const dir = path.includes("/") ? "/home/pyodide/" + path.slice(0, path.lastIndexOf("/")) : "/home/pyodide";
    pyodide.FS.mkdirTree(dir);
    pyodide.FS.writeFile("/home/pyodide/" + path, source, { encoding: "utf8" });
  }
  pyodide.runPython(`
import sys
if "/home/pyodide" not in sys.path:
    sys.path.insert(0, "/home/pyodide")
import web_bridge
import sympy
`);
  const version = pyodide.runPython("import sympy; sympy.__version__");
  post({ type: "ready", sympy: String(version) });
  return pyodide;
}

function post(message) {
  self.postMessage(message);
}

ready = init().catch((err) => {
  post({ type: "fatal", text: "Could not start the maths engine: " + (err && err.message ? err.message : err) });
  throw err;
});

self.onmessage = async (event) => {
  const { id, fn, args } = event.data;
  try {
    const pyodide = await ready;
    const bridge = pyodide.pyimport("web_bridge");
    try {
      const json = bridge[fn](...args);
      post({ type: "result", id, json });
    } finally {
      bridge.destroy();
    }
  } catch (err) {
    post({ type: "error", id, text: err && err.message ? String(err.message).split("\n").slice(-2).join(" ") : String(err) });
  }
};
