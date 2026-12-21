---
titulo: Facturación: control de facturas contra Magnus
claves: facturación, facturas, factura, fc, control del mes, control de facturas, punteo, punteo de iva, iibb, ingresos brutos, jurisdicción, percepción, falta cargar, mal cargada, sin archivo, export de magnus, código 32, código 36, renombrar facturas, nombre de las facturas, escaneos, ocr, qr de arca, proveedor, nota de crédito
enlace: #/fact-panel
---
Sección para **Administración, Abastecimiento, Gerencia y Sistemas**. Compara las **facturas reales** (los PDF o escaneos de la carpeta de facturas) con lo que se **cargó en Magnus** (un export que sube la persona). El portal no toca Magnus.

- **Control del mes**: se elige el mes, se sube el export de Magnus y se marca la carpeta. Resultado: *Falta cargar* (está el archivo, no está en Magnus), *Mal cargada* (con cada dato: qué dice Magnus y qué dice la factura), *Para revisar* (algo no se pudo confirmar, por ejemplo un escaneo), *Sin archivo* (está en Magnus y no en la carpeta), *No se pudo leer* y *Bien cargada*. Se baja a Excel.
- **Qué se compara**: número, proveedor, fecha de emisión, vencimiento, neto, IVA por alícuota, percepción de IIBB y su **jurisdicción**, percepción de IVA, total, y si está cargada dos veces.
- **Código 32 o 36**: si la factura está a nombre de la empresa corresponde 32; si está a consumidor final u otro, 36. Los códigos se cambian en *Ajustes*.
- **Punteo de IVA e IIBB**: una vez al mes se sube la lista de facturas del período y se controla cada una contra la factura real. Si la lista no salió de Magnus, se sube además el export.
- **Ya está resuelta**: marca lo que se corrigió (queda quién y cuándo). **Volver a controlar** usa la misma carpeta o un export nuevo, lee solo lo que cambió y conserva lo marcado.
- **Nombres de archivos**: propone «Razón social - fecha». Una persona elige cuáles cambiar; antes se guarda una copia y se puede volver atrás. Abastecimiento ve la propuesta pero no cambia nombres.
- **Lexa en Facturación**: responde «¿qué facturas faltan cargar?», «¿está bien cargada la 0003-00015201?», «facturas de tal proveedor». La contesta el propio portal: los datos de las facturas no salen a ningún servicio externo.

La lectura corre por detrás, con su tarjeta de avance, y se puede cancelar. Los escaneos necesitan el lector OCR instalado en la PC del portal (lo instala Sistemas).
