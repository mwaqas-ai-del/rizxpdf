const fs = require("fs");
const path = require("path");
const localtunnel = require("C:/Users/Ai User/AppData/Roaming/npm/node_modules/localtunnel");

const urlFile = path.join(__dirname, "localtunnel-url.txt");
const errorFile = path.join(__dirname, "localtunnel-error.txt");
const requestFile = path.join(__dirname, "localtunnel-requests.log");

fs.rmSync(urlFile, { force: true });
fs.rmSync(errorFile, { force: true });
fs.rmSync(requestFile, { force: true });

(async () => {
  const tunnel = await localtunnel({ port: 8000, host: "https://localtunnel.me", local_host: "127.0.0.1" });
  fs.writeFileSync(urlFile, tunnel.url, "utf8");
  console.log(`your url is: ${tunnel.url}`);

  tunnel.on("request", (request) => {
    fs.appendFileSync(requestFile, `${new Date().toISOString()} ${request.method} ${request.path}\n`, "utf8");
  });
  tunnel.on("error", (error) => {
    fs.appendFileSync(errorFile, `${new Date().toISOString()} ${error.stack || error.message || String(error)}\n`, "utf8");
  });
  tunnel.on("close", () => {
    fs.appendFileSync(errorFile, `${new Date().toISOString()} localtunnel closed\n`, "utf8");
  });
})().catch((error) => {
  fs.writeFileSync(errorFile, error.stack || error.message || String(error), "utf8");
  process.exit(1);
});
