---
titulo: Conexión con Google (cuenta de servicio) para las listas en Google Sheets
claves: google, cuenta de servicio, google sheets, google drive, gsheet, clave json, google_escribir, planillas de google, unidad compartida, permiso de google
enlace: #/accesos
---
Muchas listas de materiales vigentes viven en **Google Sheets**; en `Z:\Doc_Productos` hay accesos directos que apuntan a la unidad compartida `Doc_Productos` de Google Drive. Para que el portal las lea hace falta una **cuenta de servicio** de Google (un «usuario robot» con permisos propios y revocables).

- **Lectura:** sí (colores y códigos de las planillas de los accesos directos).
- **Edición:** solo la columna «Código Magnus», **solo después de que una persona apruebe una propuesta**, con el interruptor `GOOGLE_ESCRIBIR=1`, verificando antes que la celda no cambió y guardando el valor anterior.
- **Archivos en Z: y S::** el portal **nunca** los modifica.
- **La clave de la cuenta de servicio la maneja solo Nico**: no se pega en chats ni documentos. Si falta, esas listas figuran como «Google Sheets sin leer» y el pase a azul queda «a revisar».
