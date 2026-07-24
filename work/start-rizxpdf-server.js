const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const root = path.resolve(__dirname, "..");
const log = fs.openSync(path.join(__dirname, "uvicorn-8000.log"), "a");
const err = fs.openSync(path.join(__dirname, "uvicorn-8000.err.log"), "a");

const child = spawn(
  path.join(root, ".venv", "Scripts", "python.exe"),
  ["-m", "uvicorn", "rizxpdf.app:app", "--host", "127.0.0.1", "--port", "8000"],
  {
    cwd: root,
    detached: true,
    stdio: ["ignore", log, err],
    windowsHide: true,
  },
);

child.unref();
console.log(child.pid);
