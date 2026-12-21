"""Roles y permisos del SERVPORT.

El portal tiene tres módulos:
  - Códigos y documentación (cambios de código en planillas, revisiones, Magnus...): solo las áreas técnicas.
  - Cronos: grupos de trabajo, proyectos, tareas del mes y cronómetro de tiempos: todas las áreas.
  - Facturación: control de las facturas de proveedores contra lo cargado en Magnus: Administración, Abastecimiento, Gerencia y Sistemas.

«Administración» y «Colaborador» no ven el módulo de códigos ni la documentación."""

DOC_ROLES = ["Abastecimiento", "Ingeniería", "Gerencia", "Sistemas"]      # áreas que usan el módulo de códigos
CRONO_ONLY_ROLES = ["Administración", "Colaborador"]                          # áreas que no usan el módulo de códigos
ROLES = DOC_ROLES + CRONO_ONLY_ROLES                                         # todas las áreas que se pueden asignar
FACT_ROLES = ["Administración", "Abastecimiento", "Gerencia", "Sistemas"]       # áreas que usan Facturación (nunca el usuario de servicio: las facturas no salen del portal)

# Cronos: cada grupo de trabajo es de un área. Cada persona ve solo los grupos de su área; Gerencia y Sistemas ven todos.
#   ingenieria:     trabaja por proyectos; cada proyecto nuevo trae las tareas fijas del grupo.
#   administracion: trabaja por mes; tareas que se repiten todos los meses y tareas eventuales del mes.
AREAS = {"ingenieria": "Ingeniería", "administracion": "Administración"}
AREA_DE_ROL = {"Ingeniería": "ingenieria", "Abastecimiento": "ingenieria", "Colaborador": "ingenieria",
               "Administración": "administracion"}


def area_de(role):
    """Área de grupos que ve una persona según su rol. None: Gerencia y Sistemas (ven todas)."""
    return AREA_DE_ROL.get(role)


# Usuario de servicio (n8n, asistente): puede mirar, pedir cambios y avisar codigos que faltan. Nunca aprueba, revierte ni administra.
SERVICE_ROLE = "Automatización"

PERMS = {
    # ---- módulo Códigos y documentación
    "view": DOC_ROLES + [SERVICE_ROLE],
    "create": DOC_ROLES + [SERVICE_ROLE],
    "request": ["Abastecimiento", "Sistemas", SERVICE_ROLE],          # avisar que falta un codigo
    "codegen": ["Ingeniería", "Sistemas"],              # generar codigos
    "approve": ["Ingeniería", "Gerencia", "Sistemas"],
    "pickfolders": ["Ingeniería", "Gerencia", "Sistemas"],
    "retry": ["Ingeniería", "Gerencia", "Sistemas"],
    "revert": ["Gerencia", "Sistemas"],
    "revs": ["Ingeniería", "Gerencia", "Sistemas"],
    "cleanup": ["Ingeniería", "Sistemas"],
    "cleanup_view": ["Ingeniería", "Sistemas", SERVICE_ROLE],        # solo mirar que habria para limpiar (n8n lo usa cada semana)
    "magnus": DOC_ROLES + [SERVICE_ROLE],
    "magnus_run": ["Ingeniería", "Sistemas", SERVICE_ROLE],      # n8n lo ejecuta cada semana
    "magnus_alta": ["Abastecimiento", "Ingeniería", "Sistemas"],
    "audit": ["Gerencia", "Sistemas"],
    "links": ["Ingeniería", "Gerencia", "Sistemas"],    # ver el estado de los accesos directos
    "links_fix": ["Sistemas"],                           # repararlos
    # ---- pase de verde a azul (pedidos con documentación completa): proponer lo hace el portal; autorizar, una persona
    "pase_ver": DOC_ROLES + [SERVICE_ROLE],
    "pase_evaluar": ["Ingeniería", "Sistemas", SERVICE_ROLE],        # n8n lo ejecuta periódicamente
    "pase_autorizar": ["Ingeniería", "Gerencia", "Sistemas"],        # nunca el usuario de servicio
    # ---- envío a Producción de los pedidos que ya están en azul (n8n arma y manda el mail; el portal decide qué falta enviar)
    "produccion_ver": DOC_ROLES + [SERVICE_ROLE],
    "produccion_enviar": ["Ingeniería", "Gerencia", "Sistemas", SERVICE_ROLE],    # marcar enviados (n8n, después de mandar el mail)
    "produccion_admin": ["Ingeniería", "Gerencia", "Sistemas"],                    # inicializar la línea de base y reenviar: solo personas
    # ---- números e inconsistencias de las carpetas de Z (se calculan en el portal; solo lectura)
    "zstats_ver": DOC_ROLES + [SERVICE_ROLE],
    "zstats_refrescar": ["Ingeniería", "Sistemas", SERVICE_ROLE],
    "zstats_exportar": DOC_ROLES,                                       # bajar a Excel las filas naranja (Ingeniería) y amarillas (Abastecimiento)
    # ---- derivar una consulta a una persona (Slack o mail) cuando el Asistente no la resuelve
    "derivar_crear": list(ROLES),
    "derivar_ver": list(ROLES),
    # ---- agentes de n8n: ven y proponen (con permisos mínimos por agente); una persona aprueba siempre
    "agente_ver": DOC_ROLES,
    "agente_aprobar": ["Ingeniería", "Gerencia", "Sistemas"],
    # ---- módulo Cronos (tiempos y proyectos)
    "crono": list(ROLES),                                # usar el cronómetro en los grupos donde es miembro
    "crono_admin": ["Gerencia", "Sistemas"],             # ver todos los grupos, nombrar líderes, corregir tiempos de todos, auditoría
    "crono_mes": ["Administración", "Gerencia", "Sistemas"],          # pantalla «Tareas del mes» (grupos de Administración)
    "crono_valores": ["Gerencia", "Sistemas"],           # valor hora de cada persona, importes y facturación
    "crono_magnus": ["Ingeniería", "Gerencia", "Sistemas", SERVICE_ROLE],   # leer los pedidos de Magnus y armar proyectos (n8n lo programa)
    # ---- módulo Facturación
    "fact_ver": FACT_ROLES,                              # ver controles, buscar y abrir facturas, preguntarle a Lexa
    "fact_control": FACT_ROLES,                          # hacer controles y punteos, marcar lo resuelto
    "fact_renombrar": ["Administración", "Gerencia", "Sistemas"],     # cambiar el nombre de los archivos (es lo único que escribe en la carpeta)
    "fact_config": ["Administración", "Gerencia", "Sistemas"],        # CUIT propio, códigos 32/36, tolerancia
    # ---- administración
    "admin": ["Sistemas"],
    "borrado": ["Sistemas"],                              # borrar pedidos, auditoría, solicitudes, etc.: solo Sistemas y siempre con su PIN
}


class PermissionDenied(Exception):
    pass


def can(role, perm):
    return role in PERMS.get(perm, [])


def require(user, perm):
    if not user or not can(user["role"], perm):
        raise PermissionDenied(f"Tu área ({user['role'] if user else '—'}) no tiene permiso para esto.")
