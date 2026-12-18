// Reloj de escritorio de Cronos: una ventana chica, sin marco, siempre encima de las demás, que muestra la pantalla /reloj del portal.
// No guarda claves ni datos propios: toda la información sale del portal; acá solo se resuelve cómo se ve en la PC.
const { app, BrowserWindow, Tray, Menu, Notification, globalShortcut, powerMonitor, ipcMain, nativeImage, screen, shell } = require('electron');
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
// Se recuerda: el tamaño y lugar de la ventana grande, el lugar de la chica, si va encima y en qué modo quedó.
let guardado = {};
function guardarEstado() {
  if (!ventana || ventana.isDestroyed()) return;
  const b = ventana.getBounds();
  if (modo === 'mini') guardado.mini = { x: b.x, y: b.y }; else guardado.normal = b;
  guardado.encima = ventana.isAlwaysOnTop(); guardado.modo = modo;
  try { fs.writeFileSync(estadoArchivo(), JSON.stringify(guardado)); } catch (e) { /* no es grave */ }
}

const MINI = { width: 176, height: 46 };
let ventana = null, bandeja = null, saliendo = false, modo = 'normal', ultimo = { corre: false, off: false, texto: '', largo: false, horas: 0, tarea: '' }, avisoLargo = false;

function posicionValida(b) {
  return screen.getAllDisplays().some((d) => b.x < d.bounds.x + d.bounds.width - 40 && b.x + b.width > d.bounds.x + 40 && b.y >= d.bounds.y - 10 && b.y < d.bounds.y + d.bounds.height - 40);
}

function crearVentana() {
  guardado = leerEstado();
  const g = guardado.normal || {};
  const area = screen.getPrimaryDisplay().workArea;
  const ancho = Math.max(300, g.width || 420), alto = Math.max(200, g.height || 280);
  const pos = g.x !== undefined && posicionValida({ x: g.x, y: g.y, width: ancho, height: alto }) ? { x: g.x, y: g.y } : { x: area.x + area.width - ancho - 16, y: area.y + area.height - alto - 16 };
  ventana = new BrowserWindow({
    ...pos, width: ancho, height: alto, minWidth: 300, minHeight: 200,
    frame: false, resizable: true, maximizable: false, fullscreenable: false, skipTaskbar: false,
    alwaysOnTop: guardado.encima !== false, backgroundColor: '#070707', title: 'Reloj · Cronos', icon: icono(),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true, nodeIntegration: false, backgroundThrottling: false },
  });
  ventana.setAlwaysOnTop(guardado.encima !== false, 'screen-saver');
  ventana.setMenuBarVisibility(false);
  ventana.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  ventana.webContents.on('will-navigate', (e, url) => { if (!url.startsWith(PORTAL)) { e.preventDefault(); shell.openExternal(url); } });
  if (guardado.modo === 'mini') ponerModo('mini', true);
  cargar();
  ventana.webContents.on('did-fail-load', () => {                       // portal apagado o PC sin red: reintenta solo
    ventana.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(
      '<body style="margin:0;background:#070707;color:#e9e6e1;font-family:Segoe UI,sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;text-align:center;-webkit-app-region:drag">' +
      '<div><h2 style="letter-spacing:.1em">SERVELEC · RELOJ</h2><p style="color:#8d8780">No se pudo llegar al portal.<br>Reintentando…</p></div></body>'));
    setTimeout(cargar, 10000);
  });
  ventana.on('close', (e) => { if (!saliendo) { e.preventDefault(); ventana.hide(); } guardarEstado(); });   // la X lo esconde; se sale desde el ícono
  ventana.on('moved', guardarEstado);
  ventana.on('resized', guardarEstado);
}
// Achicar = la ventana pasa a mostrar solo los números, chicos, y se queda en la esquina donde estaba (no se va a ningún lado).
function ponerModo(nuevo, inicio) {
  if (!ventana || ventana.isDestroyed() || (nuevo === modo && !inicio)) return;
  if (!inicio) guardarEstado();                      // deja anotado el lugar del modo que se abandona
  const b = ventana.getBounds();
  const area = screen.getDisplayMatching(b).workArea;
  const derecha = b.x + b.width / 2 > area.x + area.width / 2, abajo = b.y + b.height / 2 > area.y + area.height / 2;
  modo = nuevo;
  let destino;
  if (nuevo === 'mini') {
    const w = MINI.width, h = MINI.height, m = guardado.mini;
    destino = m && posicionValida({ x: m.x, y: m.y, width: w, height: h }) ? { x: m.x, y: m.y, width: w, height: h }
      : { x: derecha ? b.x + b.width - w : b.x, y: abajo ? b.y + b.height - h : b.y, width: w, height: h };
    ventana.setMinimumSize(1, 1); ventana.setResizable(false);
  } else {
    const n = guardado.normal || {}, w = Math.max(300, n.width || 420), h = Math.max(200, n.height || 280);
    destino = { x: derecha ? b.x + b.width - w : b.x, y: abajo ? b.y + b.height - h : b.y, width: w, height: h };
    ventana.setResizable(true); ventana.setMinimumSize(300, 200);
  }
  ventana.setBounds(destino);
  ventana.setAlwaysOnTop(ventana.isAlwaysOnTop() || nuevo === 'mini', 'screen-saver');
  ventana.setOpacity(nuevo === 'mini' ? 0.88 : 1);
  if (!ventana.isVisible()) ventana.showInactive();
  if (!inicio) { ventana.webContents.send('rj:modo', nuevo); guardarEstado(); }
  armarMenuBandeja();
}
const alternarModo = () => ponerModo(modo === 'mini' ? 'normal' : 'mini');
const accionPagina = (a) => { if (ventana && !ventana.isDestroyed()) ventana.webContents.send('rj:accion', a); };
const cargar = () => { if (ventana && !ventana.isDestroyed()) ventana.loadURL(URL_RELOJ); };

function icono() {
  // ícono simple dibujado (cuadrado oscuro con un reloj rojo): no depende de archivos externos
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" rx="12" fill="#111"/><circle cx="32" cy="34" r="19" fill="none" stroke="#ff3b2f" stroke-width="5"/><path d="M32 34V22M32 34l9 5" stroke="#ff3b2f" stroke-width="5" stroke-linecap="round"/><rect x="26" y="7" width="12" height="6" rx="2" fill="#ff3b2f"/></svg>';
  return nativeImage.createFromDataURL('data:image/svg+xml;base64,' + Buffer.from(svg).toString('base64'));
}

function mostrar() { if (!ventana) return; if (modo === 'mini') ponerModo('normal'); if (!ventana.isVisible()) ventana.show(); ventana.focus(); }

// Ícono junto al reloj de Windows: cambia de color según el estado y su texto dice qué se está haciendo.
function iconoEstado(color) {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" rx="12" fill="#111"/><circle cx="32" cy="34" r="19" fill="none" stroke="${color}" stroke-width="5"/><path d="M32 34V22M32 34l9 5" stroke="${color}" stroke-width="5" stroke-linecap="round"/><rect x="26" y="7" width="12" height="6" rx="2" fill="${color}"/></svg>`;
  return nativeImage.createFromDataURL('data:image/svg+xml;base64,' + Buffer.from(svg).toString('base64')).resize({ width: 16, height: 16 });
}
const COLORES = { corre: '#ff3b2f', pausa: '#ffb020', off: '#77706a' };
let colorActual = '';
function armarMenuBandeja() {
  if (!bandeja) return;
  bandeja.setContextMenu(Menu.buildFromTemplate([
    { label: ultimo.texto || 'Reloj · Cronos', enabled: false },
    { type: 'separator' },
    { label: ultimo.corre ? 'Pausar (Ctrl+Alt+P)' : 'Iniciar la última tarea (Ctrl+Alt+P)', click: () => accionPagina('alternar') },
    { label: modo === 'mini' ? 'Agrandar (Ctrl+Alt+M)' : 'Achicar a la esquina (Ctrl+Alt+M)', click: alternarModo },
    { label: 'Mostrar el reloj grande', click: mostrar },
    { label: 'Siempre encima de las demás ventanas', type: 'checkbox', checked: ventana.isAlwaysOnTop(), click: (i) => { ventana.setAlwaysOnTop(i.checked, 'screen-saver'); guardarEstado(); } },
    { label: 'Abrir el portal en el navegador', click: () => shell.openExternal(PORTAL) },
    { label: 'Empezar con Windows', type: 'checkbox', checked: app.getLoginItemSettings().openAtLogin, click: (i) => app.setLoginItemSettings({ openAtLogin: i.checked }) },
    { type: 'separator' },
    { label: 'Salir', click: () => { saliendo = true; app.quit(); } },
  ]));
}
function crearBandeja() {
  bandeja = new Tray(iconoEstado(COLORES.off));
  bandeja.setToolTip('Reloj · Cronos');
  bandeja.on('click', mostrar);                      // clic en el ícono: trae el reloj; el menú sale con el clic derecho
  armarMenuBandeja();
}
function notificar(titulo, cuerpo) {
  if (!Notification.isSupported()) return;
  const n = new Notification({ title: titulo, body: cuerpo, icon: icono(), silent: false });
  n.on('click', mostrar); n.show();
}

// Lo que cuenta la pantalla del portal: estado del cronómetro. Solo se aceptan mensajes de la propia pantalla del portal.
const delPortal = (ev) => { try { return ev.senderFrame && ev.senderFrame.url.startsWith(PORTAL + '/reloj'); } catch (e) { return false; } };
ipcMain.on('rj:modo', (ev, m) => { if (delPortal(ev)) ponerModo(m === 'mini' ? 'mini' : 'normal'); });
ipcMain.handle('rj:obtener-modo', (ev) => (delPortal(ev) ? modo : 'normal'));
ipcMain.on('rj:estado', (ev, e) => {
  if (!delPortal(ev) || !bandeja) return;
  const cambioMenu = e.corre !== ultimo.corre || e.off !== ultimo.off;
  ultimo = e;
  const color = e.off ? COLORES.off : (e.corre ? COLORES.corre : COLORES.pausa);
  if (color !== colorActual) { colorActual = color; bandeja.setImage(iconoEstado(color)); }
  bandeja.setToolTip(('Cronos · ' + (e.texto || '')).slice(0, 120));
  if (cambioMenu) armarMenuBandeja();
  if (e.largo && !avisoLargo) { avisoLargo = true; notificar('¿Se olvidó el cronómetro?', `Lleva más de ${e.horas} h corriendo en: ${e.tarea}. Tocá para verlo.`); }
  if (!e.largo) avisoLargo = false;
});

// una sola copia por persona: si se abre otra, trae la que ya está
if (!app.requestSingleInstanceLock()) { app.quit(); } else {
  app.on('second-instance', mostrar);
  app.whenReady().then(() => {
    app.setAppUserModelId('ar.com.servelec.reloj-cronos');
    if (!fs.existsSync(estadoArchivo()) && app.isPackaged) app.setLoginItemSettings({ openAtLogin: true });   // la primera vez queda para arrancar con Windows
    crearVentana(); crearBandeja();
    // atajos que funcionan aunque otra ventana esté al frente
    try { globalShortcut.register('Control+Alt+P', () => accionPagina('alternar')); } catch (e) { /* otro programa ya lo usa */ }
    try { globalShortcut.register('Control+Alt+M', alternarModo); } catch (e) { /* idem */ }
    // al volver de bloquear o suspender la PC, si el cronómetro seguía corriendo se avisa (no se pausa solo: eso es decisión de la empresa)
    const alVolver = () => { if (ultimo.corre) notificar('Tu cronómetro sigue corriendo', `${ultimo.texto}. Si ya no estás con esa tarea, pausalo.`); };
    powerMonitor.on('unlock-screen', alVolver); powerMonitor.on('resume', alVolver);
  });
  app.on('will-quit', () => globalShortcut.unregisterAll());
  app.on('window-all-closed', () => { /* queda en la bandeja */ });
  app.on('before-quit', () => { saliendo = true; });
}
