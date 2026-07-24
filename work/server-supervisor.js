const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const root = path.resolve(__dirname, "..");
const pidFile = path.join(__dirname, "uvicorn-supervisor.pid");
const logFile = path.join(__dirname, "uvicorn-supervisor.log");
const errFile = path.join(__dirname, "uvicorn-supervisor.err.log");

fs.writeFileSync(pidFile, String(process.pid), "utf8");

function append(file, message) {
  fs.appendFileSync(file, `${new Date().toISOString()} ${message}\n`, "utf8");
}

function start() {
  append(logFile, "starting uvicorn on 127.0.0.1:8000");
  const child = spawn(
    path.join(root, ".venv", "Scripts", "python.exe"),
    ["-m", "uvicorn", "rizxpdf.app:app", "--host", "127.0.0.1", "--port", "8000"],
    {
      cwd: root,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    },
  );

  child.stdout.on("data", (chunk) => fs.appendFileSync(logFile, chunk));
  child.stderr.on("data", (chunk) => fs.appendFileSync(errFile, chunk));
  child.on("exit", (code, signal) => {
    append(errFile, `uvicorn exited code=${code} signal=${signal}; restarting in 2s`);
    setTimeout(start, 2000);
  });
}

start();
setInterval(() => {}, 60_000);
