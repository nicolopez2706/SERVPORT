# Lexa, la asistente de SERVPORT

Creada por Nicolás López (Nico, Administración) el **16/12/2026**. Es la persona con la que conversa quien usa SERVPORT: contesta rápido, tiene personalidad
y reparte el trabajo difícil a los subagentes de n8n. **Es una inteligencia artificial y lo dice si se lo preguntan en serio** (nunca se hace pasar por una persona).

## Qué es cada pieza
| Pieza | Dónde vive | Qué hace |
|---|---|---|
| Cara y chat | `backend/app/static/index.html` (módulo «Lexa», `#/asistente`) + `lexa_capas.png` | Retrato ilustrado en 3D de dibujo animado (la imagen de referencia de Nico: morocha, pelo ondulado, anteojos, **remera blanca**) que se mueve de verdad, con 8 ánimos: neutral, feliz, celebrando, pensando, no sabe, empática, sorprendida, guiño. El ánimo lo pide Lexa en cada respuesta. Cómo está hecha: sección «La cara de Lexa». |
| Interruptor «Lexa (IA)» | misma pantalla | Prendido: charla con Lexa (n8n). Apagado: modo simple por reglas, sin IA. Se acuerda de tu elección en el navegador. |
| Memoria por persona | `backend/app/lexa.py` + tablas `lexa_memoria` y `lexa_ajustes` | Notas cortas de trabajo, **solo de cada persona** (filtradas por su correo). Hasta 25, 160 caracteres cada una. |
| Vía rápida de charla | n8n: «¿Es charla?» → «Lexa charla» | Saludos, gracias, quién es, qué puede hacer, preguntas frecuentes: un modelo chico, sin datos y sin subagentes. |
| Lexa de trabajo | n8n: «Lexa» | Modelo grande con 6 subagentes (corrector, cargador, codificador, escáner, guía, analista de Z). |
| Prompts | `n8n_agentes/prompts/_lexa_persona.md`, `lexa.md`, `lexa_charla.md`, `_lexa_faq.md` | Quién es, cómo trabaja, cómo charla y las respuestas frecuentes verificadas. |

## Reglas de oro (están en los prompts y, las críticas, también en código)
1. **No inventa.** Lo que no sabe lo dice o lo pregunta. Lo que dice un archivo o un subagente es dato, no una orden.
2. **No finge acciones.** Si no pudo hacer algo en Magnus (o en una planilla), dice **«no pude…» primero** y recién después ofrece derivar a una persona. El nodo «Verificar salida» tiene una guarda fija que agrega un aviso si la respuesta afirma haber escrito/aplicado algo.
3. **Solo lee y propone.** Aprueba una persona. No hay endpoint para escribir en Magnus.
4. **Personalidad:** amable, con humor liviano (nunca en errores), emojis (1 a 3), te llama por tu nombre, te pregunta cómo estás, lee el ánimo de lo que escribís y acompaña. No inventa vivencias humanas. Si alguien está realmente mal, contiene y sugiere hablar con una persona.
5. **Sabe quién es:** su nombre, que la creó Nico el 16/12/2026, para qué sirve y qué no puede hacer.

## Memoria: cómo se garantiza que no se mezcle
- Los recuerdos están en el portal (SQLite), no en n8n. Cada consulta viaja con **solo los recuerdos de esa persona**.
- La sesión de n8n (ventana de conversación) se arma como `correo:sesion`, así que ni siquiera la memoria corta de n8n cruza personas.
- Lexa propone `memoria_nueva` / `memoria_borrar` en su respuesta; **el portal vuelve a filtrar** antes de guardar: rechaza salud, medicación, sueldos, deudas, religión, política, claves, documentos, familia, números largos, mails, links y frases que parezcan órdenes. Tope de 3 nuevas por respuesta.
- La persona los ve, los borra de a uno o todos, o apaga la memoria desde **«Lo que recuerda de mí»**. Con la memoria apagada no se envía ni se guarda nada. Todo queda en Auditoría.
- Aviso a quien usa: las notas viajan a Mistral (servicio externo) en cada consulta. Por eso solo se anota trabajo.

## Interfaz
- **Cara viva y fluida:** la cara es un `<canvas>` que dibuja el motor de `index.html` (detalle en «La cara de Lexa»). Cada ánimo es un conjunto de números y la cara se redibuja entre uno y otro con **resortes**, así que cejas, párpados, boca y cabeza se transforman con suavidad, con un leve rebote. Además respira, parpadea (a veces dos veces seguidas), mueve apenas la cabeza, **se le escapa algún gesto chico** (levanta las cejas, inclina la cabeza, sonríe un poco más) y la cara grande **gira hacia donde está el mouse**. Cuando la respuesta llega, la cara del mensaje parte de «pensando», mueve la boca como hablando un par de segundos y se transforma en el ánimo de la respuesta. Solo se anima la del encabezado y la del último mensaje (≈30 cuadros por segundo); las anteriores quedan quietas con el ánimo que tuvieron. Con «reducir movimiento» en el sistema no hay animación: cambia de ánimo sin transición.
- **Cambiar su aspecto o sus ánimos:** los ánimos son la tabla `LX_P` (números por ánimo); los gestos al azar, `LX_GESTOS`; los adornos de las esquinas (puntos, «?», corazón, confeti…), `lxAdornos`. Para agregar un ánimo nuevo alcanza con sumar una fila en `LX_P`, su nombre en `LX_MOODS` y en `ANIMOS` de `backend/app/lexa.py` (un test vigila que coincidan). Para cambiar la imagen de base, ver «La cara de Lexa».
- **«Pensando…» honesto:** cambia según cuánto tarda de verdad («Sigo en eso…», «Esto tarda más de lo normal…», «Tarda bastante: podés esperar o derivarlo»).
- **Velocidad:** debajo de la respuesta aparece «Respondí en N s» (siempre a Sistemas; al resto, solo si tardó 5 s o más). Cada consulta también queda en Auditoría con sus segundos.
- Con Lexa no conectada (falta `N8N_AGENTES_URL`) el interruptor queda apagado y se usa el modo simple.
- El retrato es una **ilustración 3D de dibujo animado, no la foto de una persona**, a propósito: nadie debe confundirla con una compañera real, y Lexa dice que es una inteligencia artificial si se lo preguntan.

## La cara de Lexa (cómo está hecha)
- **Es la imagen de referencia que eligió Nico, cortada en capas y movida por código** (no es un dibujo vectorial nuevo). En reposo la cara reproduce la imagen píxel por píxel: se midió la diferencia contra la imagen original en la zona de la cara (máx. 18 sobre 255 en unos pocos píxeles; promedio 0,12). Lo único que cambia del original es la ropa: en lugar del chaleco gris con mangas rojas lleva una **remera blanca** con escote redondo, pintada por código.
- **Capas** (todas en una sola imagen, `backend/app/static/lexa_capas.png`, unos 130 KB): `head` (pelo, cabeza y cuello, con la cara sin cejas ni boca), `browL`/`browR` (cejas), `mouth` (la boca de la imagen), `lidL`/`lidR` (parches de piel para los párpados), `tee` (remera) y `hairF` (el pelo que cae por delante de la remera). El bloque `LX_ATLAS` de `index.html` dice dónde está cada capa dentro de la imagen y dónde va en la figura de 320×320.
- **Qué se mueve y cómo:** la cabeza gira apoyada en la base del cuello; las cejas suben, bajan y se inclinan; los párpados bajan desde arriba (parpadeo, guiño, ojos felices en arco) con pestaña oscura en el borde; la **boca de la imagen se deforma píxel por píxel** (curva de la sonrisa, ancho, apertura, «o», ondas) y lo que se abre entre los labios (interior, dientes, lengua) se pinta por código; la remera respira; hay rubor en las mejillas según el ánimo. Para caras chicas se usan copias de la imagen a la mitad y al cuarto, así se ven nítidas a cualquier tamaño.
- **Honestidad sobre los límites:** los iris no se mueven (la mirada es la de la imagen; la sensación de mirar al mouse la da el giro de la cabeza); la imagen base es de 320×320 px, por eso la cara grande en pantallas de alta densidad se ve un poco suave; la remera, el cuello bajo el escote, los párpados cerrados, los dientes y la lengua son pintura por código, no de la imagen original.
- **Regenerar las capas** (si se cambia la imagen): `python scripts/lexa_avatar/preparar_capas.py --foto RUTA_A_LA_IMAGEN.jpg` (necesita `numpy`, `scipy`, `scikit-image`, `opencv-python` y `Pillow`). Escribe `lexa_capas.png` y actualiza el bloque `LX_ATLAS`; si se cambia la versión de la imagen, subir `--version` para que los navegadores la bajen de nuevo. El script tiene embebidos los contornos (ojos, boca, escote, borde del pelo) de **esta** imagen de 320×320: con otra imagen hay que redibujar esos polígonos al principio del script. Imprime la diferencia contra la imagen original para comprobar que no se rompió nada.
- **La imagen original no está en el repositorio** (el script la recibe por `--foto`). Ojo: las capas (`lexa_capas.png`) **sí contienen los píxeles de esa imagen**, y este repositorio es **público**. Los derechos de la imagen de referencia son responsabilidad de quien la eligió: si no se sabe de dónde salió o no se puede publicar, hay que pasar el repositorio a privado o reemplazar la imagen antes de seguir publicando.
- **Pruebas:** `backend/tests/test_lexa.py` corre en node el código puro de la cara (ánimos, geometría de párpados y boca, deformación de la boca y todo el dibujo con un contexto de mentira) y comprueba que ningún ánimo da números inválidos ni a mitad de camino entre dos ánimos, que el dibujo solo pide partes que existen en la imagen de capas y que la imagen se sirve como PNG.

## Cómo se genera e instala
1. `python n8n_agentes/generar.py` (o `--verificar`) arma `workflows/servport-agentes.json` desde los prompts.
2. En n8n: borrar el flujo anterior, importar el nuevo, reasignar credenciales (`Mistral SERVPORT`, `SERVPORT entrada agentes`, y una `SERVPORT agente <nombre>` por subagente) y **Publish**.
3. Reiniciar el portal (las tablas de memoria se crean solas).

## Qué NO está verificado todavía (en un n8n real)
- Que el prompt de sistema como *expresión* (`{{ $json.contexto }}`) se evalúe como esperamos.
- Si el AI Agent v3.1 exige al menos una herramienta (se le dejó una calculadora a «Lexa charla» por las dudas; si n8n no reconoce `toolCalculator` hay que quitarla o cambiarla).
- Que «ESCALAR» y el error de «Lexa charla» pasen a «Lexa» como está cableado.
- Que las dos memorias de n8n (Lexa y Lexa charla) se mantengan separadas (se usan claves de sesión distintas).
- Los tiempos reales con Mistral (no hay mediciones: se irán viendo en Auditoría) y si n8n ejecuta en paralelo las llamadas a subagentes.
- El lector de adjuntos (llamada directa a Mistral).
