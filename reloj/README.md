# Reloj de Cronos (escritorio)

Ventana chica, sin marco, **siempre encima** de las demás, con dígitos tipo display (rojo sobre negro) que muestra el pedido › equipo › tarea
que se está cronometrando y el tiempo corrido. Pausar/iniciar con el botón o con la barra espaciadora. Ícono junto al reloj de Windows
(clic derecho: siempre encima, abrir el portal, empezar con Windows, salir). Arranca con la PC. Una sola copia por usuario.

La pantalla es `GET /reloj` del portal (`backend/app/static/reloj.html`); este programa solo la muestra. No guarda nada propio:
usa el mismo correo y clave del portal. Si el portal no contesta no inventa tiempo: pasa a gris «Sin conexión».
También se puede abrir `http://servelecfin01:8000/reloj` en cualquier navegador.

## Armar el programa para Windows (en una PC con Node.js)
```powershell
cd C:\proyecto-servelec\reloj
npm install
npm run empaquetar
```
Sale `dist\RelojCronos-win32-x64\` (unos 360 MB, 160 MB comprimido). Esa carpeta se copia a cada PC (por ejemplo `C:\RelojCronos`) y se abre
`RelojCronos.exe`. La dirección del portal está en `portal.txt` junto al `.exe` (una línea); también sirve `--portal=URL`.

## Probar sin empaquetar
`npm install` y `npm start` (con `PORTAL_URL=http://127.0.0.1:8000` si el portal corre en la misma PC).
