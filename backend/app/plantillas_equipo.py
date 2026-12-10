"""Cronos · tareas prearmadas de cada tipo de equipo.

Son las listas que Ingeniería de Producto usa hoy en la planilla PSEG04-R05 (transcritas de las fotos que pasó Nico y
confirmadas contra la planilla). Cada equipo de un pedido es de un tipo y, al elegirle el tipo, se le copia su lista.

Este archivo solo tiene datos (no importa nada del portal): db.py lo usa para cargar las listas en la base la primera
vez. Una vez cargadas, lo que se cambie en la base NO se pisa al actualizar el portal.

El número («3.2.1») dice de qué tarea cuelga cada una: 3.2.1 es una subtarea de 3.2, que es subtarea de 3."""

TIPOS = {
    "equipo": "Equipos",
    "banco": "Bancos",
    "transformador": "Transformadores",
    "estandar": "Estándar",
}
# cómo se llaman en la columna TIPO de la planilla (vacío o «-» = estándar)
CODIGO_PLANILLA = {"equipo": "EQ", "banco": "BB", "transformador": "TR", "estandar": "-"}

# (número, nombre) en el orden en que se muestran
PLANTILLAS = {
    "equipo": [
        ("1", "ANALISIS"),
        ("2", "LDM"),
        ("3", "DOC PRODUCCION"),
        ("3.1", "ELECTRICO"),
        ("3.2", "TOPOGRAFICO"),
        ("3.2.1", "MECANICO"),
        ("3.3", "SOFTWARE"),
        ("4", "DOC PRODUCTOS"),
        ("4.1", "ETIQUETAS"),
        ("4.2", "MANUAL"),
        ("4.3", "PEM PDE"),
        ("4.4", "SERIGRAFIA"),
        ("5", "VERIFICACION"),
        ("6", "VALIDACION"),
    ],
    "banco": [
        ("1", "ANALISIS"),
        ("2", "LDM"),
        ("3", "DOC PRODUCCION"),
        ("3.2", "TOPOGRAFICO"),
        ("3.2.1", "MECANICO"),
        ("4", "DOC PRODUCTOS"),
        ("4.1", "ETIQUETAS"),
        ("4.2", "MANUAL"),
        ("4.3", "PEM PDE"),
        ("4.4", "SERIGRAFIA"),
        ("5", "VERIFICACION"),
        ("6", "VALIDACION"),
    ],
    "transformador": [
        ("1", "ANALISIS"),
        ("2", "CALCULO"),
        ("3", "HDR"),
        ("3.1", "ELECTRICO"),
        ("3.2", "MECANICO"),
        ("3.3", "LDM"),
        ("4", "DOC PRODUCTOS"),
        ("5", "VERIFICACION"),
        ("6", "VALIDACION"),
    ],
    "estandar": [
        ("1", "ANALISIS"),
    ],
}


def titulo(numero, nombre):
    """Cómo se escribe una tarea: «3.2.1- MECANICO» (igual que en la planilla)."""
    return f"{numero}- {nombre}"


def padre_de(numero):
    """Número de la tarea de la que cuelga: «3.2.1» → «3.2»; «3» → None."""
    return numero.rsplit(".", 1)[0] if "." in numero else None


def clave_orden(numero):
    """Para ordenar «1, 2, 3, 3.1, 3.2, 3.2.1, 3.10» como números y no como texto."""
    out = []
    for parte in str(numero or "").split("."):
        out.append((0, int(parte)) if parte.isdigit() else (1, parte))
    return out
