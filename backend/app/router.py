"""Rutas de la API sin depender de ningun framework: dispatch(metodo, ruta, query, cuerpo, token).
FastAPI (main.py) y el servidor de prueba usan esta misma tabla."""
import re
import traceback

from . import agentes, assistant, borrado, cronos, cruce_amarillos, cruce_ejecutar, cronos_equipos, cronos_fijas, derivaciones, engine, events, exportar_listas, facturacion, facturacion_lexa, informe_pedido, lexa, magnus, pase_azul, produccion, progreso, services, zstats
from .config import settings
from .permissions import PERMS, ROLES, PermissionDenied, require
from .security import make_token, read_token


def _id(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        raise ValueError("Falta elegir a qué corresponde (identificador inválido).")


class HttpError(Exception):
    def __init__(self, status, detail):
        self.status, self.detail = status, detail


def _perms(u):
    # «zstats_exportar» solo se ofrece si la exportación está prendida en esta PC (EXPORTAR_LISTAS=1): así la pantalla ni aparece donde no corresponde
    return [p for p, roles in PERMS.items() if u["role"] in roles and (p != "zstats_exportar" or exportar_listas.habilitada())]


def _login(u, m, q, b):
    try:
        user = services.authenticate(b.get("email", ""), b.get("password", ""))
    except services.LoginLocked as e:
        raise HttpError(429, str(e))
    if not user:
        raise HttpError(401, "Correo o clave incorrectos.")
    return {"token": make_token(user["email"]), "user": user, "perms": _perms(user), "read_only": settings.read_only}


def _health(u, m, q, b):
    require(u, "admin")
    exe = engine.find_soffice()
    return {"docs_root": str(settings.docs_root), "docs_root_exists": settings.docs_root.exists(),
            "data_dir": str(settings.data_dir), "libreoffice": exe, "read_only": settings.read_only, "n8n": {"configured": bool(settings.n8n_url), "secret": bool(settings.n8n_secret)}, "formatos": sorted(engine.EXTS)}


def _me(u, m, q, b):
    perms = _perms(u)
    return {"user": u, "perms": perms, "read_only": settings.read_only, "roles": ROLES,
            "warnings": engine.system_warnings(settings.docs_root, wait=False) if "view" in perms else [],
            "docs_root": str(settings.docs_root) if "view" in perms else ""}


PUBLIC = {("POST", "/api/login")}
# Con la clave inicial o restablecida solo se puede ver quien es y cambiarla; todo lo demas se habilita al cambiarla.
SOLO_CAMBIAR_CLAVE = {("GET", "/api/me"), ("POST", "/api/me/password")}

ROUTES = [
    ("POST", r"/api/login", _login),
    ("GET", r"/api/me", _me),
    # el reloj de escritorio renueva su sesión mientras está abierto (con la sesión todavía vigente): así no pide la clave cada 10 horas
    ("POST", r"/api/me/renovar", lambda u, m, q, b: {"token": make_token(u["email"])}),
    ("POST", r"/api/me/password", lambda u, m, q, b: services.change_password(u, b.get("current", ""), b.get("new", ""))),
    ("GET", r"/api/health", _health),
    ("POST", r"/api/events/test", lambda u, m, q, b: (require(u, "admin"), events.send_test(u["email"]))[1]),
    ("POST", r"/api/assistant/agentes", lambda u, m, q, b: agentes.consultar(u, b)),
    ("GET", r"/api/lexa", lambda u, m, q, b: lexa.estado(u)),
    ("GET", r"/api/lexa/memoria", lambda u, m, q, b: lexa.listar(u)),
    ("POST", r"/api/lexa/memoria/borrar", lambda u, m, q, b: lexa.olvidar(u, b.get("id"), b.get("todo") is True)),
    ("POST", r"/api/lexa/memoria/ajuste", lambda u, m, q, b: lexa.ajustar(u, b.get("activa"))),
    ("POST", r"/api/assistant", lambda u, m, q, b: assistant.handle(u, b)),
    ("GET", r"/api/people", lambda u, m, q, b: services.people(u)),
    ("GET", r"/api/codes", lambda u, m, q, b: services.catalog_list(u, q.get("q", ""))),
    ("POST", r"/api/codes", lambda u, m, q, b: services.generate_code(u, b.get("code"), b.get("desc"), b.get("kind", ""), b.get("alts"), b.get("request_id"))),
    ("GET", r"/api/codificacion/familias", lambda u, m, q, b: services.codif_familias(u)),
    ("POST", r"/api/codificacion/leer", lambda u, m, q, b: services.codif_leer(u, b.get("code", ""))),
    ("POST", r"/api/codificacion/generar", lambda u, m, q, b: services.codif_generar(u, b.get("familia", ""), b.get("valores"))),
    ("GET", r"/api/codes/([^/]+)", lambda u, m, q, b: services.code_info(u, m[0])),
    ("GET", r"/api/requests", lambda u, m, q, b: services.list_requests(u, q.get("status"))),
    ("POST", r"/api/requests", lambda u, m, q, b: services.request_code(u, b.get("what"), b.get("kind", ""))),
    ("POST", r"/api/requests/(\d+)/reject", lambda u, m, q, b: services.reject_request(u, int(m[0]), b.get("note", "")) or {"ok": True}),
    ("POST", r"/api/preview", lambda u, m, q, b: services.preview(u, b)),
    ("POST", r"/api/orders", lambda u, m, q, b: services.create_order(u, b.get("type", "codigo"), b.get("params", {}))),
    ("GET", r"/api/orders", lambda u, m, q, b: services.list_orders(u, q.get("status"))),
    ("GET", r"/api/orders/(\d+)", lambda u, m, q, b: services.get_order(u, int(m[0]))),
    ("GET", r"/api/orders/(\d+)/export", lambda u, m, q, b: informe_pedido.exportar(u, int(m[0]))),
    ("POST", r"/api/orders/(\d+)/approve", lambda u, m, q, b: services.approve(u, int(m[0]), b.get("comment", ""), b.get("folders"))),
    ("POST", r"/api/orders/(\d+)/retry", lambda u, m, q, b: services.reintentar(u, int(m[0]))),
    # ---- borrado de datos (solo Sistemas, siempre con PIN propio)
    ("GET", r"/api/borrado", lambda u, m, q, b: borrado.estado(u)),
    ("POST", r"/api/borrado/pin", lambda u, m, q, b: borrado.poner_pin(u, b.get("pin"), b.get("password", ""), b.get("pin_actual", ""))),
    ("POST", r"/api/borrado/vista", lambda u, m, q, b: borrado.vista(u, b.get("categoria"), b.get("filtros"))),
    ("POST", r"/api/borrado/ejecutar", lambda u, m, q, b: borrado.borrar(u, b.get("categoria"), b.get("filtros"), b.get("pin"), b.get("esperado"), b.get("password"))),
    ("GET", r"/api/borrado/registro", lambda u, m, q, b: borrado.registro(u)),
    ("POST", r"/api/orders/(\d+)/skip-pending", lambda u, m, q, b: services.omitir_pendientes(u, int(m[0]), b.get("comment", ""))),
    ("POST", r"/api/orders/(\d+)/reject", lambda u, m, q, b: services.reject(u, int(m[0]), b.get("comment", ""))),
    ("POST", r"/api/orders/(\d+)/cancel", lambda u, m, q, b: services.cancel(u, int(m[0]))),
    ("POST", r"/api/orders/(\d+)/revert", lambda u, m, q, b: services.revert(u, int(m[0]))),
    ("GET", r"/api/conv", lambda u, m, q, b: services.list_conv(u)),
    ("GET", r"/api/conv/([^/]+)/([^/]+)", lambda u, m, q, b: services.get_conv(u, m[0], m[1])),
    ("GET", r"/api/search", lambda u, m, q, b: services.search(u, q.get("q", ""))),
    ("GET", r"/api/search/archivo", lambda u, m, q, b: services.search_file(u, q.get("rel", ""))),
    ("GET", r"/api/revisions", lambda u, m, q, b: services.revision_status(u, q.get("forzar") in ("1", "true", "si"))),
    ("GET", r"/api/cleanup/preview", lambda u, m, q, b: services.cleanup_preview(u)),
    ("GET", r"/api/cleanup/comparar", lambda u, m, q, b: services.cleanup_compare(u, q.get("id", ""))),
    ("GET", r"/api/cleanup/archivo", lambda u, m, q, b: services.cleanup_file(u, q.get("rel", ""))),
    ("POST", r"/api/cleanup/deshacer", lambda u, m, q, b: services.undo_cleanup(u, b.get("limpieza", ""))),
    ("POST", r"/api/cleanup", lambda u, m, q, b: services.run_cleanup(u, bool(b.get("dry_run", True)), b.get("acciones"), b.get("decisiones"))),
    ("GET", r"/api/links", lambda u, m, q, b: services.links_report(u)),
    ("POST", r"/api/links/repair", lambda u, m, q, b: services.links_repair(u, bool(b.get("dry_run", True)))),
    ("GET", r"/api/cruce-amarillos/estado", lambda u, m, q, b: cruce_amarillos.estado(u)),
    ("POST", r"/api/cruce-amarillos", lambda u, m, q, b: cruce_amarillos.cruce(u, b)),
    ("POST", r"/api/cruce-amarillos/pedido", lambda u, m, q, b: cruce_ejecutar.crear_pedido(u, b)),
    ("GET", r"/api/magnus", lambda u, m, q, b: magnus.estado(u)),
    ("POST", r"/api/magnus/run", lambda u, m, q, b: magnus.ejecutar(u)),
    ("GET", r"/api/magnus/informe", lambda u, m, q, b: magnus.informe(u, q.get("name", ""))),
    ("GET", r"/api/changes", lambda u, m, q, b: services.changes_log(u, q.get("q", ""))),
    ("GET", r"/api/audit", lambda u, m, q, b: services.list_audit(u)),
    ("GET", r"/api/users", lambda u, m, q, b: services.list_users(u)),
    ("POST", r"/api/users", lambda u, m, q, b: services.create_user(u, b.get("email", ""), b.get("name", ""), b.get("role", ""), b.get("password", ""), bool(b.get("force_change")))),
    ("POST", r"/api/users/([^/]+)/reset", lambda u, m, q, b: services.reset_password(u, m[0], b.get("password", ""), bool(b.get("force_change")))),
    ("DELETE", r"/api/users/([^/]+)", lambda u, m, q, b: services.delete_user(u, m[0])),
    ("PATCH", r"/api/users/([^/]+)", lambda u, m, q, b: services.set_role(u, m[0], b.get("role"), b.get("active")) or {"ok": True}),
    # ---------------- Cronos: grupos, proyectos, tareas y tiempos
    ("GET", r"/api/agente/producto", lambda u, m, q, b: agentes.producto(u, q.get("codigo", ""))),
    ("GET", r"/api/agente/lista", lambda u, m, q, b: agentes.lista(u, q.get("codigo", ""))),
    ("GET", r"/api/agente/lista/comparar", lambda u, m, q, b: agentes.comparar_lista(u, q.get("codigo", ""))),
    ("GET", r"/api/agente/magnus", lambda u, m, q, b: agentes.magnus_buscar(u, q.get("texto", ""), q.get("codigo", ""))),
    ("GET", r"/api/derivaciones/areas", lambda u, m, q, b: derivaciones.areas(u)),
    ("GET", r"/api/derivaciones", lambda u, m, q, b: derivaciones.listar(u, q.get("estado") or None)),
    ("POST", r"/api/derivaciones", lambda u, m, q, b: derivaciones.crear(u, b.get("area"), b.get("via"), b.get("mensaje"), b.get("contexto", ""))),
    ("POST", r"/api/derivaciones/(\d+)/atender", lambda u, m, q, b: derivaciones.atender(u, int(m[0]), b.get("nota", ""))),
    ("GET", r"/api/produccion", lambda u, m, q, b: produccion.estado(u)),
    ("GET", r"/api/produccion/pendientes", lambda u, m, q, b: produccion.pendientes(u)),
    ("POST", r"/api/produccion/inicializar", lambda u, m, q, b: produccion.inicializar(u)),
    ("POST", r"/api/produccion/marcar", lambda u, m, q, b: produccion.marcar(u, b.get("internos"), b.get("lote", ""))),
    ("POST", r"/api/produccion/reenviar/(\d+)", lambda u, m, q, b: produccion.reenviar(u, m[0])),
    ("GET", r"/api/agente/ayuda", lambda u, m, q, b: agentes.ayuda(u, q.get("tema", ""), q.get("pregunta", ""))),
    ("GET", r"/api/agente/pedido/estado", lambda u, m, q, b: agentes.estado_pedido(u, q.get("pedido", ""))),
    ("GET", r"/api/agente/resumen", lambda u, m, q, b: agentes.resumen(u)),
    ("GET", r"/api/agente/z/resumen", lambda u, m, q, b: agentes.z_resumen(u, q.get("familia", ""))),
    ("GET", r"/api/agente/z/inconsistencias", lambda u, m, q, b: agentes.z_inconsistencias(u, q.get("tipo", ""), q.get("familia", ""), q.get("limite") or 40)),
    ("GET", r"/api/agente/derivar/areas", lambda u, m, q, b: agentes.derivar_areas(u)),
    ("GET", r"/api/progreso", lambda u, m, q, b: progreso.listar()),
    ("POST", r"/api/progreso/cancelar", lambda u, m, q, b: progreso.pedir_cancelar(u, str(b.get("id", "")))),
    ("GET", r"/api/zstats", lambda u, m, q, b: zstats.resumen(u, q.get("familia", ""))),
    ("GET", r"/api/zstats/inconsistencias", lambda u, m, q, b: zstats.inconsistencias(u, q.get("tipo", ""), q.get("familia", ""), q.get("limite") or 40)),
    ("GET", r"/api/zstats/omitidos", lambda u, m, q, b: zstats.omitidos(u, q.get("familia", ""))),
    ("GET", r"/api/zstats/exportar", lambda u, m, q, b: exportar_listas.exportar(u, q.get("color", "todos"), q.get("familia", ""))),
    ("POST", r"/api/zstats/refrescar", lambda u, m, q, b: zstats.refrescar(u)),
    ("GET", r"/api/agente/magnus/campos-alta", lambda u, m, q, b: agentes.campos_alta(u)),
    ("GET", r"/api/agente/codigo/familias", lambda u, m, q, b: agentes.codigo_familias(u)),
    ("GET", r"/api/agente/codigo/leer", lambda u, m, q, b: agentes.codigo_leer(u, q.get("codigo", ""))),
    ("POST", r"/api/agente/codigo/armar", lambda u, m, q, b: agentes.codigo_armar(u, b.get("familia"), b.get("valores"))),
    ("GET", r"/api/agente/doc/escanear", lambda u, m, q, b: agentes.doc_escanear(u, q.get("familia", ""), q.get("limite") or 200)),
    ("POST", r"/api/agente/propuestas", lambda u, m, q, b: agentes.crear_propuesta(u, b.get("tipo"), b.get("datos"), b.get("clave"))),
    ("GET", r"/api/propuestas-agentes", lambda u, m, q, b: agentes.listar_propuestas(u, q.get("estado") or None)),
    ("POST", r"/api/propuestas-agentes/(\d+)/aprobar", lambda u, m, q, b: agentes.decidir_propuesta(u, int(m[0]), True, b.get("nota", ""))),
    ("POST", r"/api/propuestas-agentes/(\d+)/rechazar", lambda u, m, q, b: agentes.decidir_propuesta(u, int(m[0]), False, b.get("nota", ""))),
    ("GET", r"/api/pase-azul", lambda u, m, q, b: pase_azul.listar(u, q.get("estado") or None)),
    ("POST", r"/api/pase-azul/evaluar", lambda u, m, q, b: pase_azul.evaluar(u, b.get("simular") in (True, "1", "si", "true"), b.get("origen") or None)),
    ("GET", r"/api/pase-azul/(\d+)", lambda u, m, q, b: pase_azul.ver(u, int(m[0]))),
    ("POST", r"/api/pase-azul/(\d+)/autorizar", lambda u, m, q, b: pase_azul.autorizar(u, int(m[0]), b.get("nota", ""))),
    ("POST", r"/api/pase-azul/(\d+)/rechazar", lambda u, m, q, b: pase_azul.rechazar(u, int(m[0]), b.get("motivo", ""))),
    ("GET", r"/api/crono/resumen", lambda u, m, q, b: cronos.resumen(u)),
    ("GET", r"/api/crono/reloj", lambda u, m, q, b: cronos.reloj(u)),
    ("GET", r"/api/crono/opciones", lambda u, m, q, b: cronos.opciones(u)),
    ("GET", r"/api/crono/grupos", lambda u, m, q, b: cronos.listar_grupos(u, q.get("archivados") in ("1", "true"))),
    ("POST", r"/api/crono/grupos", lambda u, m, q, b: cronos.crear_grupo(u, b.get("nombre"), b.get("descripcion", ""), b.get("area"))),
    ("GET", r"/api/crono/grupos/(\d+)", lambda u, m, q, b: cronos.obtener_grupo(u, int(m[0]))),
    ("PATCH", r"/api/crono/grupos/(\d+)", lambda u, m, q, b: cronos.editar_grupo(u, int(m[0]), b)),
    ("POST", r"/api/crono/grupos/(\d+)/miembros", lambda u, m, q, b: cronos.agregar_miembro(u, int(m[0]), b.get("email"), bool(b.get("lider")))),
    ("POST", r"/api/crono/grupos/(\d+)/miembros/quitar", lambda u, m, q, b: cronos.quitar_miembro(u, int(m[0]), b.get("email"))),
    ("POST", r"/api/crono/proyectos", lambda u, m, q, b: cronos.crear_proyecto(u, _id(b.get("grupo_id")), b.get("nombre"), b.get("descripcion", ""), b.get("cliente", ""), b.get("vence"), b.get("tarifa"), b.get("con_fijas", True) not in (False, "0", "no", "false"))),
    # tareas que se repiten: todos los meses (tareas del mes) o en cada proyecto nuevo del grupo
    ("GET", r"/api/crono/meses", lambda u, m, q, b: cronos_fijas.meses_resumen(u)),
    ("GET", r"/api/crono/grupos/(\d+)/mes", lambda u, m, q, b: cronos_fijas.ver_mes(u, int(m[0]), q.get("mes"))),
    ("POST", r"/api/crono/grupos/(\d+)/mes", lambda u, m, q, b: cronos_fijas.crear_tarea_mes(u, int(m[0]), b.get("mes"), b)),
    ("POST", r"/api/crono/fijas", lambda u, m, q, b: cronos_fijas.crear_fija(u, _id(b.get("grupo_id")), b.get("tipo"), b, b.get("repetir", "si"), b.get("mes"))),
    ("PATCH", r"/api/crono/fijas/(\d+)", lambda u, m, q, b: cronos_fijas.editar_fija(u, int(m[0]), b)),
    ("POST", r"/api/crono/fijas/(\d+)/baja", lambda u, m, q, b: cronos_fijas.baja_fija(u, int(m[0]), b.get("motivo", ""))),
    # equipos de un pedido, subtareas y pedidos de Magnus
    ("GET", r"/api/crono/plantillas-equipo", lambda u, m, q, b: cronos_equipos.plantillas(u)),
    ("POST", r"/api/crono/proyectos/(\d+)/equipos", lambda u, m, q, b: cronos_equipos.crear_equipo(u, int(m[0]), b.get("codigo"), b.get("descripcion", ""), b.get("cantidad"), b.get("tipo"))),
    ("POST", r"/api/crono/equipos/(\d+)/tipo", lambda u, m, q, b: cronos_equipos.elegir_tipo(u, int(m[0]), b.get("tipo"), b.get("motivo", ""))),
    ("POST", r"/api/crono/equipos/(\d+)/descartar", lambda u, m, q, b: cronos_equipos.descartar_equipo(u, int(m[0]), b.get("motivo", ""))),
    ("POST", r"/api/crono/equipos/(\d+)/restaurar", lambda u, m, q, b: cronos_equipos.restaurar_equipo(u, int(m[0]))),
    ("POST", r"/api/crono/equipos/(\d+)/tareas", lambda u, m, q, b: cronos_equipos.crear_tarea_equipo(u, int(m[0]), b.get("titulo"), b.get("descripcion", ""), b.get("responsable"), b.get("vence"), b.get("prioridad", "media"), b.get("estimado_h"))),
    ("POST", r"/api/crono/tareas/(\d+)/subtareas", lambda u, m, q, b: cronos_equipos.crear_subtarea(u, int(m[0]), b.get("titulo"), b.get("descripcion", ""), b.get("responsable"), b.get("vence"), b.get("prioridad", "media"), b.get("estimado_h"))),
    ("GET", r"/api/crono/magnus", lambda u, m, q, b: cronos_equipos.estado_magnus(u)),
    ("POST", r"/api/crono/magnus/sincronizar", lambda u, m, q, b: cronos_equipos.sincronizar(u, b.get("simular") in (True, "1", "si", "true"), b.get("origen") or None)),
    ("GET", r"/api/crono/proyectos/(\d+)", lambda u, m, q, b: cronos.obtener_proyecto(u, int(m[0]))),
    ("PATCH", r"/api/crono/proyectos/(\d+)", lambda u, m, q, b: cronos.editar_proyecto(u, int(m[0]), b)),
    ("POST", r"/api/crono/tareas", lambda u, m, q, b: cronos.crear_tarea(u, _id(b.get("proyecto_id")), b.get("titulo"), b.get("descripcion", ""), b.get("responsable"), b.get("vence"), b.get("prioridad", "media"), b.get("estimado_h"))),
    ("GET", r"/api/crono/tareas/(\d+)", lambda u, m, q, b: cronos.obtener_tarea(u, int(m[0]))),
    ("PATCH", r"/api/crono/tareas/(\d+)", lambda u, m, q, b: cronos.editar_tarea(u, int(m[0]), b)),
    ("POST", r"/api/crono/tareas/(\d+)/derivar", lambda u, m, q, b: cronos.derivar(u, int(m[0]), b.get("para"), b.get("nota", ""))),
    ("POST", r"/api/crono/tareas/(\d+)/iniciar", lambda u, m, q, b: cronos.iniciar(u, int(m[0]))),
    ("POST", r"/api/crono/pausar", lambda u, m, q, b: cronos.pausar(u)),
    ("POST", r"/api/crono/detener", lambda u, m, q, b: cronos.detener_de(u, b.get("email"), b.get("motivo", ""))),
    ("POST", r"/api/crono/registros", lambda u, m, q, b: cronos.cargar_registro(u, _id(b.get("tarea_id")), b.get("inicio"), b.get("fin"), b.get("nota", ""), b.get("motivo", ""), b.get("email"))),
    ("PATCH", r"/api/crono/registros/(\d+)", lambda u, m, q, b: cronos.corregir_registro(u, int(m[0]), b)),
    ("POST", r"/api/crono/registros/(\d+)/eliminar", lambda u, m, q, b: cronos.eliminar_registro(u, int(m[0]), b.get("motivo", ""))),
    ("POST", r"/api/crono/registros/(\d+)/restaurar", lambda u, m, q, b: cronos.restaurar_registro(u, int(m[0]), b.get("motivo", ""))),
    ("GET", r"/api/crono/equipo", lambda u, m, q, b: cronos.equipo(u)),
    ("POST", r"/api/crono/valores", lambda u, m, q, b: cronos.cargar_valor(u, b.get("email"), b.get("valor"), b.get("desde"))),
    ("GET", r"/api/crono/valores/([^/]+)", lambda u, m, q, b: cronos.historial_valores(u, m[0])),
    ("POST", r"/api/crono/supervisores", lambda u, m, q, b: cronos.dar_supervisor(u, b.get("email"), b.get("activo", True) is not False)),
    ("POST", r"/api/crono/permisos", lambda u, m, q, b: cronos.dar_permiso(u, b.get("email"), b.get("activo", True) is not False, b.get("hasta"))),
    ("GET", r"/api/crono/informe", lambda u, m, q, b: cronos.informe(u, q)),
    ("GET", r"/api/crono/exportar", lambda u, m, q, b: cronos.exportar(u, q)),
    ("GET", r"/api/crono/auditoria", lambda u, m, q, b: cronos.auditoria(u, q)),
    # ------------------------- Facturación (facturas de proveedores contra Magnus) -------------------------
    ("GET", r"/api/facturacion/panel", lambda u, m, q, b: facturacion.panel(u)),
    ("GET", r"/api/facturacion/carpetas", lambda u, m, q, b: facturacion.carpetas(u, q.get("periodo", ""))),
    ("GET", r"/api/facturacion/ajustes", lambda u, m, q, b: facturacion.ver_ajustes(u)),
    ("POST", r"/api/facturacion/ajustes", lambda u, m, q, b: facturacion.guardar_ajustes(u, b)),
    ("GET", r"/api/facturacion/controles", lambda u, m, q, b: facturacion.listar(u, q.get("tipo", ""))),
    ("POST", r"/api/facturacion/controles", lambda u, m, q, b: facturacion.crear_control(u, b)),
    ("GET", r"/api/facturacion/controles/(\d+)", lambda u, m, q, b: facturacion.ver(u, int(m[0]))),
    ("POST", r"/api/facturacion/controles/(\d+)/repetir", lambda u, m, q, b: facturacion.repetir(u, int(m[0]), b)),
    ("GET", r"/api/facturacion/controles/(\d+)/excel", lambda u, m, q, b: facturacion.exportar(u, int(m[0]))),
    ("POST", r"/api/facturacion/items/(\d+)", lambda u, m, q, b: facturacion.marcar(u, int(m[0]), b)),
    ("GET", r"/api/facturacion/archivo", lambda u, m, q, b: facturacion.archivo(u, q.get("rel", ""))),
    ("GET", r"/api/facturacion/buscar", lambda u, m, q, b: facturacion.buscar(u, q.get("texto", ""))),
    ("POST", r"/api/facturacion/leer", lambda u, m, q, b: facturacion.leer_carpeta(u, b)),
    ("GET", r"/api/facturacion/nombres", lambda u, m, q, b: facturacion.proponer(u, q.get("carpeta", ""))),
    ("POST", r"/api/facturacion/nombres", lambda u, m, q, b: facturacion.renombrar(u, b)),
    ("GET", r"/api/facturacion/nombres/historial", lambda u, m, q, b: facturacion.historial_nombres(u)),
    ("POST", r"/api/facturacion/nombres/deshacer", lambda u, m, q, b: facturacion.deshacer(u, b.get("lote"))),
    ("POST", r"/api/facturacion/lexa", lambda u, m, q, b: facturacion_lexa.consultar(u, b)),
]
_COMPILED = [(meth, re.compile("^" + pat + "$"), fn) for meth, pat, fn in ROUTES]


def dispatch(method, path, query=None, body=None, token=None):
    """Devuelve (status_http, objeto_json)."""
    query, body = query or {}, body or {}
    path = path.rstrip("/") or "/"
    try:
        matched = None
        for meth, rx, fn in _COMPILED:
            m = rx.match(path)
            if m and meth == method:
                matched = (fn, m.groups())
                break
            if m:
                matched = matched or "method"
        if matched is None:
            raise HttpError(404, "Ruta inexistente.")
        if matched == "method":
            raise HttpError(405, "Método no permitido.")
        fn, groups = matched
        user = None
        if (method, path) not in PUBLIC:
            email = read_token(token) if token else None
            user = services.get_user(email) if email else None
            if not user:
                raise HttpError(401, "Ingresá de nuevo.")
            if agentes.es_agente(user) and not path.startswith("/api/agente/"):
                raise HttpError(403, "Un agente solo puede usar sus herramientas (/api/agente/…).")        # mínimo privilegio: un token de agente no sirve para nada más
            if user.get("must_change") and (method, path) not in SOLO_CAMBIAR_CLAVE:
                raise HttpError(403, "Tenés que cambiar tu clave antes de seguir.")
        return 200, fn(user, groups, query, body)
    except HttpError as e:
        return e.status, {"detail": e.detail}
    except PermissionDenied as e:
        return 403, {"detail": str(e)}
    except LookupError as e:
        return 404, {"detail": str(e)}
    except ValueError as e:
        return 400, {"detail": str(e)}
    except Exception as e:  # error inesperado: se informa sin tirar el servidor
        traceback.print_exc()
        return 500, {"detail": f"Error interno: {type(e).__name__}: {e}"}
