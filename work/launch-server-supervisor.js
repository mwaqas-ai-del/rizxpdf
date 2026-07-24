const { spawn } = require("child_process");
const path = require("path");

const child = spawn(process.execPath, [path.join(__dirname, "server-supervisor.js")], {
  cwd: path.resolve(__dirname, ".."),
  detached: true,
  stdio: "ignore",
  windowsHide: true,
});

child.unref();
console.log(child.pid);
