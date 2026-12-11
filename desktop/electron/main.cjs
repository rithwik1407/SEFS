// SEFS desktop shell.
// Starts the Python engine on a free localhost port with a per-launch random
// token, waits until it is healthy, then opens the window. The renderer is
// sandboxed: no Node, context isolation on, and it only learns the API address
// and token through the preload bridge.

const { app, BrowserWindow, dialog, ipcMain, shell } = require("electron");
const { spawn, spawnSync } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const path = require("node:path");

const TOKEN = crypto.randomBytes(24).toString("hex");
const isDev = Boolean(process.env.SEFS_DEV_URL);
let port = 0;
let backend = null;
let restarts = 0;
let quitting = false;
let win = null;

const configPath = () => path.join(app.getPath("userData"), "config.json");

function loadConfig() {
  try {
    return JSON.parse(fs.readFileSync(configPath(), "utf-8"));
  } catch {
    return { root: path.join(app.getPath("documents"), "SEFS Workspace") };
  }
}

function saveConfig(cfg) {
  fs.mkdirSync(path.dirname(configPath()), { recursive: true });
  fs.writeFileSync(configPath(), JSON.stringify(cfg, null, 2));
}

function backendDir() {
  return app.isPackaged ? path.join(process.resourcesPath, "backend") : path.join(__dirname, "..", "..", "backend");
}

function pythonCommand() {
  if (process.env.SEFS_PYTHON) return [process.env.SEFS_PYTHON, []];
  const venv = path.join(__dirname, "..", "..", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  if (fs.existsSync(venv)) return [venv, []];
  if (process.platform === "win32") return ["py", ["-3"]];
  return ["python3", []];
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const p = srv.address().port;
      srv.close(() => resolve(p));
    });
    srv.on("error", reject);
  });
}

function healthy() {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/health", timeout: 1000 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function waitHealthy(ms = 60000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await healthy()) return true;
    await new Promise((r) => setTimeout(r, 300));
  }
  return false;
}

function startBackend() {
  const cfg = loadConfig();
  fs.mkdirSync(cfg.root, { recursive: true });
  const [cmd, pre] = pythonCommand();
  const args = [...pre, "-m", "sefs", "serve", "--root", cfg.root, "--port", String(port)];
  const logFile = fs.createWriteStream(path.join(app.getPath("userData"), "backend.log"), { flags: "a" });
  backend = spawn(cmd, args, {
    cwd: backendDir(),
    env: { ...process.env, SEFS_API_TOKEN: TOKEN, PYTHONPATH: backendDir(), PYTHONUNBUFFERED: "1" },
    windowsHide: true,
  });
  backend.stdout.pipe(logFile);
  backend.stderr.pipe(logFile);
  backend.on("exit", (code) => {
    backend = null;
    if (quitting) return;
    if (restarts < 3) {
      restarts += 1;
      setTimeout(startBackend, 1000 * restarts);
    } else {
      dialog.showErrorBox("SEFS engine stopped",
        `The background engine exited (code ${code}). See ${path.join(app.getPath("userData"), "backend.log")}.`);
    }
  });
}

function stopBackend() {
  if (!backend) return;
  if (process.platform === "win32") {
    spawnSync("taskkill", ["/pid", String(backend.pid), "/T", "/F"], { windowsHide: true });
  } else {
    backend.kill("SIGTERM");
  }
  backend = null;
}

async function createWindow() {
  win = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 900,
    minHeight: 600,
    backgroundColor: "#eef1f4",
    title: "SEFS",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  // Never navigate away from the app or open arbitrary windows.
  win.webContents.on("will-navigate", (e, url) => {
    if (!url.startsWith(process.env.SEFS_DEV_URL || "file://")) e.preventDefault();
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("https://")) shell.openExternal(url);
    return { action: "deny" };
  });
  if (isDev) await win.loadURL(process.env.SEFS_DEV_URL);
  else await win.loadFile(path.join(__dirname, "..", "dist", "index.html"));
}

ipcMain.on("sefs:config", (e) => {
  e.returnValue = { apiBase: `http://127.0.0.1:${port}`, token: TOKEN };
});

ipcMain.handle("sefs:pick-folder", async () => {
  const res = await dialog.showOpenDialog(win, {
    title: "Choose the folder SEFS should organize",
    properties: ["openDirectory", "createDirectory"],
  });
  if (res.canceled || !res.filePaths[0]) return null;
  saveConfig({ ...loadConfig(), root: res.filePaths[0] });
  return res.filePaths[0];
});

ipcMain.handle("sefs:remember-root", (_e, root) => {
  if (typeof root === "string" && path.isAbsolute(root)) saveConfig({ ...loadConfig(), root });
});

app.whenReady().then(async () => {
  port = Number(process.env.SEFS_PORT) || (await freePort());
  startBackend();
  if (!(await waitHealthy())) {
    dialog.showErrorBox("SEFS could not start",
      "The Python engine did not respond. Make sure Python 3.10+ is installed and run:\n\n" +
      "  pip install -r backend/requirements.txt\n\n" +
      `Details are in ${path.join(app.getPath("userData"), "backend.log")}.`);
  }
  await createWindow();
});

app.on("before-quit", () => {
  quitting = true;
  stopBackend();
});
app.on("window-all-closed", () => app.quit());
