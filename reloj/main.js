// Reloj de escritorio de Cronos: una ventana chica, sin marco, siempre encima de las demás, que muestra la pantalla /reloj del portal.
// No guarda claves ni datos propios: toda la información sale del portal; acá solo se resuelve cómo se ve en la PC.
const { app, BrowserWindow, Tray, Menu, nativeImage, screen, shell } = require('electron');
const fs = require('fs');
const path = require('path');

// Dirección del portal: parámetro --portal=URL, variable PORTAL_URL, o el archivo portal.txt junto al programa.
function direccionPortal() {
  const arg = process.argv.find((a) => a.startsWith('--portal='));
  if (arg) return arg.slice(9).trim();
  if (process.env.PORTAL_URL) return process.env.PORTAL_URL.trim();
  for (const base of [path.dirname(process.execPath), __dirname]) {
    try { const t = fs.readFileSync(path.join(base, 'portal.txt'), 'utf8').split(/\r?\n/)[0].trim(); if (t) return t; } catch (e) { /* sigue */ }
  }
  return 'http://servelecfin01:8000';
}
const PORTAL = direccionPortal().replace(/\/+$/, '');
const URL_RELOJ = PORTAL + '/reloj';

const estadoArchivo = () => path.join(app.getPath('userData'), 'ventana.json');
function leerEstado() { try { return JSON.parse(fs.readFileSync(estadoArchivo(), 'utf8')); } catch (e) { return {}; } }
function guardarEstado(w) {
  if (!w || w.isDestroyed()) return;
  try { fs.writeFileSync(estadoArchivo(), JSON.stringify({ ...w.getBounds(), encima: w.isAlwaysOnTop() })); } catch (e) { /* no es grave */ }
}

let ventana = null, bandeja = null, saliendo = false;

function posicionValida(b) {
  return screen.getAllDisplays().some((d) => b.x < d.bounds.x + d.bounds.width - 40 && b.x + b.width > d.bounds.x + 40 && b.y >= d.bounds.y - 10 && b.y < d.bounds.y + d.bounds.height - 40);
}

function crearVentana() {
  const g = leerEstado();
  const area = screen.getPrimaryDisplay().workArea;
  const ancho = Math.max(300, g.width || 420), alto = Math.max(200, g.height || 280);
  const pos = g.x !== undefined && posicionValida({ x: g.x, y: g.y, width: ancho, height: alto }) ? { x: g.x, y: g.y } : { x: area.x + area.width - ancho - 16, y: area.y + area.height - alto - 16 };
  ventana = new BrowserWindow({
    ...pos, width: ancho, height: alto, minWidth: 300, minHeight: 200,
    frame: false, resizable: true, maximizable: false, fullscreenable: false, skipTaskbar: false,
    alwaysOnTop: g.encima !== false, backgroundColor: '#070707', title: 'Reloj · Cronos', icon: icono(),
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, backgroundThrottling: false },
  });
  ventana.setAlwaysOnTop(g.encima !== false, 'screen-saver');
  ventana.setMenuBarVisibility(false);
  ventana.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  ventana.webContents.on('will-navigate', (e, url) => { if (!url.startsWith(PORTAL)) { e.preventDefault(); shell.openExternal(url); } });
  cargar();
  ventana.webContents.on('did-fail-load', () => {                       // portal apagado o PC sin red: reintenta solo
    ventana.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(
      '<body style="margin:0;background:#070707;color:#e9e6e1;font-family:Segoe UI,sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;text-align:center;-webkit-app-region:drag">' +
      '<div><h2 style="letter-spacing:.1em">SERVELEC · RELOJ</h2><p style="color:#8d8780">No se pudo llegar al portal.<br>Reintentando…</p></div></body>'));
    setTimeout(cargar, 10000);
  });
  ventana.on('close', (e) => { if (!saliendo) { e.preventDefault(); ventana.hide(); } guardarEstado(ventana); });   // la X lo esconde; se sale desde el ícono
  ventana.on('moved', () => guardarEstado(ventana));
  ventana.on('resized', () => guardarEstado(ventana));
}
const cargar = () => { if (ventana && !ventana.isDestroyed()) ventana.loadURL(URL_RELOJ); };

function icono() {
  // ícono simple dibujado (cuadrado oscuro con un reloj rojo): no depende de archivos externos
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" rx="12" fill="#111"/><circle cx="32" cy="34" r="19" fill="none" stroke="#ff3b2f" stroke-width="5"/><path d="M32 34V22M32 34l9 5" stroke="#ff3b2f" stroke-width="5" stroke-linecap="round"/><rect x="26" y="7" width="12" height="6" rx="2" fill="#ff3b2f"/></svg>';
  return nativeImage.createFromDataURL('data:image/svg+xml;base64,' + Buffer.from(svg).toString('base64'));
}

function mostrar() { if (!ventana) return; if (!ventana.isVisible()) ventana.show(); ventana.focus(); }

function crearBandeja() {
  bandeja = new Tray(icono().resize({ width: 16, height: 16 }));
  bandeja.setToolTip('Reloj · Cronos');
  const menu = () => Menu.buildFromTemplate([
    { label: 'Mostrar el reloj', click: mostrar },
    { label: 'Siempre encima de las demás ventanas', type: 'checkbox', checked: ventana.isAlwaysOnTop(), click: (i) => { ventana.setAlwaysOnTop(i.checked, 'screen-saver'); guardarEstado(ventana); } },
    { label: 'Abrir el portal en el navegador', click: () => shell.openExternal(PORTAL) },
    { label: 'Empezar con Windows', type: 'checkbox', checked: app.getLoginItemSettings().openAtLogin, click: (i) => app.setLoginItemSettings({ openAtLogin: i.checked }) },
    { type: 'separator' },
    { label: 'Salir', click: () => { saliendo = true; app.quit(); } },
  ]);
  bandeja.on('click', mostrar);
  bandeja.on('right-click', () => bandeja.popUpContextMenu(menu()));
}

// una sola copia por persona: si se abre otra, trae la que ya está
if (!app.requestSingleInstanceLock()) { app.quit(); } else {
  app.on('second-instance', mostrar);
  app.whenReady().then(() => {
    app.setAppUserModelId('ar.com.servelec.reloj-cronos');
    if (!fs.existsSync(estadoArchivo()) && app.isPackaged) app.setLoginItemSettings({ openAtLogin: true });   // la primera vez queda para arrancar con Windows
    crearVentana(); crearBandeja();
  });
  app.on('window-all-closed', () => { /* queda en la bandeja */ });
  app.on('before-quit', () => { saliendo = true; });
}
