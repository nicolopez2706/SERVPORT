# Escaneo general de SERVPORT — 11/12/2026 14:08

Commit base: `dccb2b2` · rama `cronos/magnus-reloj-administracion`

| Revisión | Resultado | Estado |
|---|---|---|
| Pruebas automáticas | 335 passed (60 s) — medido en la corrida inicial | ✅ |
| Errores de código (pyflakes) | 60 avisos | ⚠️ |
| Seguridad del código (bandit) | 19 hallazgos de severidad media o alta | ⚠️ |
| Sintaxis de la pantalla (JS) | sintaxis correcta | ✅ |
| Recorrido de todas las pantallas con cada rol | Pantallas visitadas: 105 (todas las del menú, por cada rol). Hallazgos: 0 | ✅ |
| Botones sin acción | 80 acciones de botones, 0 sin manejo aparente | ✅ |
| Variables del .env sin documentar | 38 variables, 8 sin documentar en .env.example | ⚠️ |
| Enlaces rotos en documentos | 0 enlaces rotos | ✅ |
| Flujos de n8n | 4 flujos revisados | ✅ |
| Scripts de PowerShell (acentos/BOM) | 8 scripts, 0 con acentos y sin BOM | ✅ |
| Claves y archivos peligrosos | Sin claves ni archivos peligrosos. | ✅ |
| Pendientes marcados | 22 marcas de pendiente (TODO / COMPLETAR) | ⚠️ |
| Rutas del portal | 107 rutas, 1 públicas (sin sesión) | ✅ |
| Tamaño de archivos | archivos más grandes | ✅ |

**Revisiones con avisos: 4**

### Errores de código (pyflakes)

- `backend/app/bom_colores.py:231:14: local variable 'i' is assigned to but never used`
- `backend/app/cronos.py:1559:9: local variable 'FMT_H' is assigned to but never used`
- `backend/app/cronos.py:1560:14: local variable 'GRIS' is assigned to but never used`
- `backend/app/cronos.py:1561:17: local variable 'NEGRITA' is assigned to but never used`
- `backend/app/cronos.py:1562:9: local variable 'LINEA' is assigned to but never used`
- `backend/app/services.py:8:1: 'pathlib.Path' imported but unused`
- `backend/app/assistant.py:17:1: '.engine' imported but unused`
- `backend/tests/test_seguridad.py:290:5: local variable 'services' is assigned to but never used`
- `backend/tests/test_seguridad.py:290:15: local variable 'u' is assigned to but never used`
- `backend/tests/test_agentes.py:9:1: 'test_pase_azul._ldm' imported but unused`
- `backend/tests/test_agentes.py:9:1: 'test_pase_azul.BLANCO' imported but unused`
- `backend/tests/test_agentes.py:9:1: 'test_pase_azul.AMAR' imported but unused`
- `backend/tests/test_core.py:1:1: 'os' imported but unused`
- `backend/tests/test_core.py:136:5: local variable 'r' is assigned to but never used`
- `backend/tests/test_router.py:1:1: 'json' imported but unused`
- `backend/tests/test_router.py:4:1: 'app.security.make_token' imported but unused`
- `backend/tests/test_accesos.py:133:5: 'app.links' imported but unused`
- `backend/tests/test_agentes_n8n.py:8:1: 'pytest' imported but unused`
- `backend/tests/test_perdida_contenido.py:14:1: 'app.config.settings' imported but unused`
- `backend/tests/test_rendimiento.py:1:1: 'json' imported but unused`
- `backend/tests/test_catalogo.py:2:1: 'test_core.pedir' imported but unused`
- `backend/tests/test_catalogo.py:59:5: local variable 'r' is assigned to but never used`
- `backend/tests/test_magnus.py:99:5: local variable 'nuevo' is assigned to but never used`
- `backend/tests/test_cronos_equipos.py:151:5: local variable 'nuevo' is assigned to but never used`
- `backend/tests/test_cronos_equipos.py:333:5: local variable 'gid' is assigned to but never used`
- `backend/tests/test_cronos_equipos.py:418:5: local variable 'g' is assigned to but never used`
- `backend/tests/test_cronos_equipos.py:475:5: local variable 'consultas' is assigned to but never used`
- `backend/tests/test_cronos_equipos.py:483:9: local variable 'orig' is assigned to but never used`
- `backend/tests/test_cronos_equipos.py:645:5: local variable 'u' is assigned to but never used`
- `backend/app/bom_colores.py:231:14: local variable 'i' is assigned to but never used`
- `backend/app/cronos.py:1559:9: local variable 'FMT_H' is assigned to but never used`
- `backend/app/cronos.py:1560:14: local variable 'GRIS' is assigned to but never used`
- `backend/app/cronos.py:1561:17: local variable 'NEGRITA' is assigned to but never used`
- `backend/app/cronos.py:1562:9: local variable 'LINEA' is assigned to but never used`
- `backend/app/services.py:8:1: 'pathlib.Path' imported but unused`
- `backend/app/assistant.py:17:1: '.engine' imported but unused`
- `backend/tests/test_seguridad.py:290:5: local variable 'services' is assigned to but never used`
- `backend/tests/test_seguridad.py:290:15: local variable 'u' is assigned to but never used`
- `backend/tests/test_agentes.py:9:1: 'test_pase_azul._ldm' imported but unused`
- `backend/tests/test_agentes.py:9:1: 'test_pase_azul.BLANCO' imported but unused`

### Seguridad del código (bandit)

- `backend/app/bom_colores.py:100 B314 Using xml.etree.ElementTree.fromstring to parse untrusted XML data is known to be vulnerab`
- `backend/app/bom_colores.py:224 B314 Using xml.etree.ElementTree.fromstring to parse untrusted XML data is known to be vulnerab`
- `backend/app/bom_colores.py:225 B314 Using xml.etree.ElementTree.fromstring to parse untrusted XML data is known to be vulnerab`
- `backend/app/cronos.py:531 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/cronos.py:775 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/cronos.py:912 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/cronos_equipos.py:440 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/cronos_equipos.py:476 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/cronos_fijas.py:296 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/cronos_fijas.py:309 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/cronos_fijas.py:355 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/google_drive.py:72 B310 Audit url open for permitted schemes. Allowing use of file:/ or custom schemes is often un`
- `backend/app/magnus_pedidos.py:289 B608 Possible SQL injection vector through string-based query construction.`
- `backend/app/ods.py:88 B314 Using xml.etree.ElementTree.fromstring to parse untrusted XML data is known to be vulnerab`
- `backend/app/ods.py:91 B314 Using xml.etree.ElementTree.fromstring to parse untrusted XML data is known to be vulnerab`
- `backend/app/ods.py:109 B314 Using xml.etree.ElementTree.iterparse to parse untrusted XML data is known to be vulnerabl`
- `backend/app/ods.py:112 B314 Using xml.etree.ElementTree.fromstring to parse untrusted XML data is known to be vulnerab`
- `backend/app/pase_azul.py:104 B324 Use of weak SHA1 hash for security. Consider usedforsecurity=False`
- `backend/app/services.py:25 B608 Possible SQL injection vector through string-based query construction.`

### Variables del .env sin documentar

- `GOOGLE_CREDENCIALES`
- `GOOGLE_ESCRIBIR`
- `IGNORE_LOCKS`
- `MAGNUS_LINEAS_TIPO`
- `N8N_AGENTES_SECRET`
- `N8N_AGENTES_URL`
- `N8N_DELAY`
- `PASE_AZUL_PLAZO_DIAS`

### Pendientes marcados

- `backend/app/magnus_api.py:1`
- `backend/app/google_drive.py:270`
- `backend/app/codificacion.py:215`
- `backend/app/codificacion.py:228`
- `backend/app/codificacion.py:262`
- `backend/tests/test_agentes_n8n.py:90`
- `backend/tests/test_rendimiento.py:63`
- `docs/AGENTES_N8N.md:35`
- `docs/AGENTES_N8N.md:38`
- `docs/PENDIENTES_2026-12-11.md:22`
- `docs/PENDIENTES_2026-12-11.md:45`
- `n8n_agentes/prompts/codificador.md:23`
- `n8n_agentes/prompts/cargador_magnus.md:17`
- `n8n_agentes/prompts/cargador_magnus.md:19`
- `n8n_agentes/prompts/corrector_ldm.md:19`
- `n8n_agentes/prompts/escaner_doc.md:20`
- `n8n_agentes/prompts/orquestador.md:31`
- `workflows/servport-agentes.json:203`
- `workflows/servport-agentes.json:265`
- `workflows/servport-agentes.json:490`
- `workflows/servport-agentes.json:700`
- `workflows/servport-agentes.json:910`

### Rutas del portal

- `POST /api/login`

### Tamaño de archivos

- `5582 KB  reloj/dist/RelojCronos-win32-x64/LICENSES.chromium.html`
- `228 KB  backend/app/static/index.html`
- `91 KB  backend/app/cronos.py`
- `83 KB  workflows/servport-agentes.json`
- `75 KB  reloj/package-lock.json`
- `60 KB  backend/app/engine.py`

