// The only bridge between the sandboxed UI and the system.
const { contextBridge, ipcRenderer } = require("electron");

const cfg = ipcRenderer.sendSync("sefs:config");

contextBridge.exposeInMainWorld("sefs", {
  apiBase: cfg.apiBase,
  token: cfg.token,
  pickFolder: () => ipcRenderer.invoke("sefs:pick-folder"),
  rememberRoot: (root) => ipcRenderer.invoke("sefs:remember-root", root),
});
