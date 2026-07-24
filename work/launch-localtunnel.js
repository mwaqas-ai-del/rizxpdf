const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const script = path.join(__dirname, "start-localtunnel.js");
fs.rmSync(path.join(__dirname, "localtunnel-url.txt"), { force: true });
fs.rmSync(path.join(__dirname, "localtunnel-error.txt"), { force: true });

const child = spawn(process.execPath, [script], {
  cwd: path.resolve(__dirname, ".."),
  detached: true,
  stdio: "ignore",
  windowsHide: true,
});

child.unref();
console.log(child.pid);
