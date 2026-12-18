# Escaneo final de SERVPORT — 11/12/2026 (antes y después)

Cierre de la sesión. Escaneo inicial: `docs/escaneo/escaneo_inicial_2026-12-11.md` (commit base `dccb2b2`). Este informe se hizo con los cambios de `6cfbf2c`, `b6d2205` y la documentación de cierre.

| Revisión | Antes (inicial) | Después (final) |
|---|---|---|
| Pruebas automáticas | 335 pasan | **410 pasan** (corridas completas, 74 s) |
| Errores de código (pyflakes) | 60 avisos | 0 en el código (+60 de orden interno en pruebas, sin riesgo) |
| Seguridad (bandit) | 19 hallazgos medios/altos | **0** (XML seguro, hashes marcados `usedforsecurity=False`) |
| Pantallas recorridas por rol | 105, 0 hallazgos | **121, 0 hallazgos** |
| Botones sin acción | 80 / 0 sin manejo | 86 / 0 sin manejo |
| Variables `.env` sin documentar | 8 de 38 | **0 de 43** (+ 3 de la API de Magnus documentadas) |
| Enlaces rotos en documentos | 0 | 0 |
| Flujos de n8n | 4 | 6 (agentes, avisos, azul→Producción, + anteriores) |
| Scripts PowerShell sin BOM con acentos | 0 de 8 | 0 de 9 |
| Claves o archivos peligrosos | ninguno | ninguno |
| Marcas de pendiente (TODO/COMPLETAR) | 22 | **0** (prompts completos; el escaneo ya no cuenta las pruebas ni los textos que explican la marca) |
| Rutas del portal | 107 (1 pública) | 126 (1 pública) |

**Lo que este escaneo NO prueba** (ver `docs/PENDIENTES_2026-12-11.md` §B): ejecución en un n8n real, envío real a Slack/Gmail, Google real, Magnus real, PowerShell en Windows (incluido Magnus oculto), costos reales de los modelos.

---

Detalle de la corrida final (generado por `scripts/escaneo_general.py --sin-tests`):

# Escaneo general de SERVPORT — 11/12/2026 14:57

Commit base: `b6d2205` · rama `cronos/magnus-reloj-administracion`

| Revisión | Resultado | Estado |
|---|---|---|
| Errores de código (pyflakes) | 0 avisos en el código (+60 de orden interno en las pruebas, sin riesgo) | ✅ |
| Seguridad del código (bandit) | 0 hallazgos de severidad media o alta | ✅ |
| Sintaxis de la pantalla (JS) | sintaxis correcta | ✅ |
| Recorrido de todas las pantallas con cada rol | Pantallas visitadas: 121 (todas las del menú, por cada rol). Hallazgos: 0 | ✅ |
| Botones sin acción | 86 acciones de botones, 0 sin manejo aparente | ✅ |
| Variables del .env sin documentar | 43 variables, 0 sin documentar en .env.example | ✅ |
| Enlaces rotos en documentos | 0 enlaces rotos | ✅ |
| Flujos de n8n | 6 flujos revisados | ✅ |
| Scripts de PowerShell (acentos/BOM) | 9 scripts, 0 con acentos y sin BOM | ✅ |
| Claves y archivos peligrosos | Sin claves ni archivos peligrosos. | ✅ |
| Pendientes marcados | 0 marcas de pendiente (TODO / COMPLETAR) | ✅ |
| Rutas del portal | 126 rutas, 1 públicas (sin sesión) | ✅ |
| Tamaño de archivos | archivos más grandes | ✅ |

**Revisiones con avisos: 0**

### Rutas del portal

- `POST /api/login`

### Tamaño de archivos

- `5582 KB  reloj/dist/RelojCronos-win32-x64/LICENSES.chromium.html`
- `243 KB  backend/app/static/index.html`
- `184 KB  workflows/servport-agentes.json`
- `90 KB  backend/app/cronos.py`
- `75 KB  reloj/package-lock.json`
- `60 KB  backend/app/engine.py`

