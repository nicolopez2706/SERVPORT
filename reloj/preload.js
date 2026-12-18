// Puente mínimo y cerrado entre la pantalla del portal y el programa de escritorio (la pantalla no recibe nada más que esto).
const { contextBridge, ipcRenderer } = require('electron');
const texto = (v, n) => String(v == null ? '' : v).slice(0, n);
contextBridge.exposeInMainWorld('relojEscritorio', {
  modo: (m) => ipcRenderer.send('rj:modo', m === 'mini' ? 'mini' : 'normal'),
  obtenerModo: () => ipcRenderer.invoke('rj:obtener-modo'),
  alCambiarModo: (cb) => ipcRenderer.on('rj:modo', (_e, m) => cb(m === 'mini' ? 'mini' : 'normal')),
  alAccion: (cb) => ipcRenderer.on('rj:accion', (_e, a) => cb(texto(a, 20))),
  estado: (e) => ipcRenderer.send('rj:estado', { corre: !!(e && e.corre), off: !!(e && e.off), texto: texto(e && e.texto, 200), largo: !!(e && e.largo), horas: Number((e && e.horas) || 0) || 0, tarea: texto(e && e.tarea, 200) }),
});
