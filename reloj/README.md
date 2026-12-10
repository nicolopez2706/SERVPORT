# Reloj de Cronos (escritorio)

Ventana chica, sin marco, **siempre encima** de las demás, con dígitos tipo display (rojo sobre negro) que muestra el pedido › equipo › tarea
que se está cronometrando y el tiempo corrido. Pausar/iniciar con el botón o con la barra espaciadora. Arranca con la PC. Una sola copia por usuario.

**Achicar (▁ o Ctrl+Alt+M):** no se va: queda solo con los números, chicos, en la misma esquina de la pantalla (se arrastra a otra y recuerda el lugar).
⤢ o Ctrl+Alt+M la vuelve a agrandar. Al pasar el mouse por encima dice la tarea.

**Integración con Windows**
- Ícono junto al reloj de Windows: cambia de color (rojo corriendo, ámbar pausado, gris sin conexión) y al pasar el mouse dice el tiempo y la tarea. Clic: trae el reloj; clic derecho: menú.
- Atajos que andan con cualquier otra ventana al frente: **Ctrl+Alt+P** pausa o sigue con la última tarea; **Ctrl+Alt+M** achica o agranda.
- Avisos de Windows: «¿Se olvidó el cronómetro?» (pasa el límite de horas del portal) y «Tu cronómetro sigue corriendo» al desbloquear la PC o volver de suspensión. Nunca pausa solo.
- Siempre encima (se puede apagar), empezar con Windows, abrir el portal en el navegador, y recuerda tamaño, lugar y modo.

**Independiente del navegador:** el programa tiene su propia sesión; si se cierra la pestaña del portal, se cierra el navegador o se sale del portal en otra pestaña, el reloj sigue donde está (y el cronómetro corre en el servidor). La sesión se renueva sola mientras el reloj esté abierto (no pide la clave cada 10 horas). Si se apaga la PC más de 10 horas, pide la clave una vez.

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
