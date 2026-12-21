# Facturación

Control entre las **facturas reales** de proveedores (PDF y escaneos de una carpeta de Z:) y lo que se **cargó en Magnus**. La usan Administración, Abastecimiento, Gerencia y Sistemas.

El portal lee las facturas y el export de Magnus, y muestra diferencias. **No escribe en Magnus.** En la carpeta de facturas lo único que cambia es el nombre de los archivos, cuando una persona lo confirma.

## Pantallas

| Pantalla | Para qué |
| --- | --- |
| **Resumen** | Último control, cuántas quedan sin resolver y accesos. Avisa si falta configurar algo. |
| **Control del mes** | Se elige el mes, se sube el export de Magnus y se marca la carpeta. Dice qué falta cargar, qué está mal cargado y qué está en Magnus sin archivo. |
| **Punteo de IVA e IIBB** | Se sube la lista de facturas del período. Cada una se controla contra la factura real; si la lista no salió de Magnus, se sube además el export. |
| **Buscar facturas** | Por proveedor, número, CUIT o importe, entre todo lo que ya se leyó. |
| **Lexa en Facturación** | Preguntas en palabras: «¿qué facturas faltan cargar?», «¿está bien cargada la 0003-00015201?». |
| **Nombres de archivos** | Propone «Razón social - fecha», guarda copia y permite volver atrás. |
| **Ajustes** | CUIT de la empresa, códigos 32 y 36, tolerancia y formato de fecha. |

La lectura corre por detrás y aparece en la tarjeta de avance, abajo a la derecha. Se puede cancelar. Lo leído queda guardado: la próxima vez solo se leen los archivos nuevos o cambiados.

## Permisos

| | Administración | Abastecimiento | Gerencia | Sistemas |
| --- | --- | --- | --- | --- |
| Ver, buscar, abrir facturas, preguntar | sí | sí | sí | sí |
| Hacer controles y punteos, marcar lo resuelto | sí | sí | sí | sí |
| Cambiar nombres de archivos y deshacer | sí | no | sí | sí |
| Cambiar los ajustes | sí | no | sí | sí |
| Borrar controles o la memoria de lectura (con PIN) | no | no | no | sí |

Las demás áreas no ven la sección. En la tarjeta de avance, que ven todas, figuran solo cantidades.

## Instalación

**1. Librerías** (PowerShell común, una sola vez):

```powershell
cd C:\servport\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**2. Carpeta de facturas.** En `backend\.env`, con la ruta verdadera:

```
FACTURAS_ROOT=Z:\ruta\de\las\facturas
```

Conviene una subcarpeta por mes. El portal reconoce nombres como `2026-11`, `11-2026`, `Noviembre 2026` o `2026\11 Noviembre` y la sugiere sola; si no, se elige a mano. Después de cambiar el `.env` hay que reiniciar el portal.

**3. Lector de escaneos (Tesseract).** Sin él se leen igual los PDF comunes y el código QR de ARCA de los escaneos; faltan el resto de los datos de los escaneos. Va en la PC donde corre el portal. PowerShell **como administrador**:

```powershell
winget install --id UB-Mannheim.TesseractOCR -e
Invoke-WebRequest "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/spa.traineddata" -OutFile "C:\Program Files\Tesseract-OCR\tessdata\spa.traineddata"
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
```

La última línea tiene que mostrar `spa`. Si se instaló en otra carpeta, poner la ruta de `tesseract.exe` en `TESSERACT_PATH`, en el `.env`. Reiniciar el portal: en **Ajustes** figura «Listo» al lado de cada lector.

**4. Ajustes.** Cargar el CUIT de la empresa. Sin él, el control 32/36 se basa solo en el nombre que figura en la factura.

Otras variables: `FACT_HILOS` (facturas que se leen a la vez, de 1 a 6, por defecto 3). Con `READ_ONLY=1` todo funciona menos el cambio de nombres.

## Probar con datos inventados

```powershell
cd C:\servport\backend
.\.venv\Scripts\python.exe crear_facturas_prueba.py
$env:FACTURAS_ROOT="C:\servport\facturas_prueba"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

El primer comando muestra el CUIT inventado que hay que poner en **Ajustes**. Después, en **Control del mes**: noviembre 2026, el archivo `export_magnus_prueba.xlsx` y la carpeta `2026-11 Noviembre`. Con el lector de escaneos instalado tiene que dar:

| Resultado | Cantidad |
| --- | --- |
| Falta cargar | 1 |
| Mal cargada | 6 |
| Para revisar | 1 |
| Sin archivo | 1 |
| No se pudo leer | 1 |
| Bien cargada | 5 |

Al terminar: cerrar esa ventana (la variable vale solo ahí), poner el CUIT verdadero en Ajustes y, si se quiere, Sistemas borra el control de prueba y las facturas leídas desde la pantalla de borrado.

## Qué controla

- **Número, tipo y proveedor (CUIT).** Encuentra también las cargadas con un número mal tipeado, otro punto de venta u otro proveedor, y las cargadas dos veces.
- **Código 32 o 36.** A nombre de la empresa corresponde 32; a consumidor final u otro nombre, 36. Se controla solo en facturas; en notas de crédito y débito no, porque no se sabe qué código llevan.
- **Fecha de emisión y vencimiento.** Si el proveedor discrimina varias fechas de pago, se toma la primera que figura como vencimiento.
- **IVA** por alícuota. En facturas B y C no tiene que haber crédito fiscal cargado.
- **Percepción de IIBB**: importe y **jurisdicción** (códigos 901 a 924 del Convenio Multilateral).
- **Neto, percepciones de IVA y Ganancias, exento y total**, con la tolerancia de Ajustes (1 peso por defecto).
- **Moneda extranjera**: se pasa a pesos con la cotización de la factura, o la de Magnus si la factura no la trae, con un margen de 1 %.

### Cómo decide

De cada archivo toma los datos en este orden: código QR de ARCA, código de barras, texto del PDF y, si es un escaneo, OCR.

«Mal cargada» aparece solo si el dato de la factura es firme: viene del QR o del texto del PDF, o es de un escaneo cuya suma cierra. Si hay duda queda en **Para revisar**, con el motivo, y lo mira una persona. Los importes tienen que cumplir neto + impuestos = total para darse por buenos.

## Export de Magnus

Se aceptan `.xlsx`, `.xls`, `.ods`, `.csv`, `.txt` y tablas `.html`. Las columnas se reconocen por su título y la pantalla muestra qué se entendió de cada una. Si una sale mal, se indica a mano (letra o título) y el portal la recuerda.

Datos mínimos: número de factura, proveedor o CUIT, y total. Para controlar todo hacen falta también código de comprobante, fechas de emisión y vencimiento, neto, IVA, percepción de IIBB y su jurisdicción. Lo que no venga en el export no se controla, y la pantalla lo avisa.

## Nombres de archivos

- Formato: `Razón social - DD-MM-AAAA.pdf` (Windows no permite `/`). Se puede cambiar a `AAAA-MM-DD` en Ajustes.
- Si hay dos facturas del mismo proveedor y fecha, se agrega el número a las dos.
- Se marcan solas las propuestas seguras; las que salen de un escaneo hay que tildarlas a mano.
- Antes de cambiar cada nombre se guarda una copia en `backend\data\facturacion\respaldos` y se comprueba que quedó igual. Nunca se pisa otro archivo.
- El usuario de Windows que corre el portal necesita permiso de escritura en esa carpeta.

## Privacidad

- Las facturas se leen en la PC del portal. Ni los archivos ni sus datos salen hacia n8n, Google o un servicio de inteligencia artificial.
- Lexa en Facturación contesta con reglas escritas en el portal. Si alguien pregunta por facturas en el Asistente general, también contesta el portal y el agente externo no recibe la consulta.
- La auditoría guarda quién hizo cada cosa y cantidades, no importes ni proveedores.

## Supuestos a confirmar

Se programó sin haber visto un export real de facturas de Magnus ni la carpeta de Z:. Se probó con facturas inventadas. Falta confirmar con datos reales:

1. Los títulos de las columnas del export y si trae la jurisdicción de IIBB (y con qué código).
2. Cómo están ordenadas las carpetas de facturas.
3. Qué código llevan las notas de crédito y débito.
4. Si hay proveedores cuyo formato de factura no se lee bien. Los escaneos muy borrosos o torcidos van a quedar en «Para revisar» o «No se pudo leer».

## Archivos del módulo

`app/facturacion.py` (carpetas, controles, nombres), `facturacion_leer.py` (lectura de facturas), `facturacion_magnus.py` (lectura del export), `facturacion_control.py` (comparación), `facturacion_lexa.py`, `facturacion_excel.py`. Pruebas: `tests/test_facturacion.py` y `tests/test_facturacion_lectura.py`. Ejemplos: `crear_facturas_prueba.py`.
