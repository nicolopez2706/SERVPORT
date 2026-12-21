"""Configuracion. Todo lo que cambia entre la laptop y la computadora de la empresa va en .env."""
import os
import re
import secrets
from pathlib import Path

BASE =Path(__file__).resolve().parent.parent


def _load_env():
    f = BASE / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"'))


_load_env()

# Valores de ejemplo que NUNCA se aceptan como clave secreta (son publicos: estan en el codigo y en .env.example).
_CLAVES_PUBLICAS = {"dev-no-usar-en-produccion", "cambiar-por-una-clave-larga-y-aleatoria", "cambiar-por-una-clave-larga"}
_clave_auto = {}


def _clave_en_archivo(ruta: Path) -> str:
    """Clave secreta generada sola y guardada en DATA_DIR\\secret.key (se crea una vez y se reusa)."""
    if ruta in _clave_auto:
        return _clave_auto[ruta]
    try:
        k = ruta.read_text(encoding="utf-8").strip()
    except OSError:
        k = ""
    if len(k) < 32:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        nueva = secrets.token_urlsafe(48)
        if ruta.exists():                                         # archivo vacío o cortado: se reemplaza (de a poco, sin dejarlo a medias)
            tmp = ruta.with_suffix(".tmp")
            tmp.write_text(nueva, encoding="utf-8")
            os.replace(tmp, ruta)
            k = nueva
        else:
            try:
                with open(ruta, "x", encoding="utf-8") as f:      # "x": si otro proceso la creo justo antes, no la pisa
                    f.write(nueva)
                k = nueva
            except FileExistsError:
                k = ruta.read_text(encoding="utf-8").strip()
        try:
            os.chmod(ruta, 0o600)
        except OSError:
            pass
    _clave_auto[ruta] = k
    return k


class Settings:
    """Se lee en cada acceso para poder cambiarla en los tests."""

    @property
    def secret_key(self):
        """SECRET_KEY firma las sesiones. Si no esta en .env (o es uno de los valores de ejemplo), el portal genera una
        clave aleatoria propia y la guarda en DATA_DIR\\secret.key: nunca se usa una clave conocida."""
        k = os.getenv("SECRET_KEY", "").strip()
        if k and k not in _CLAVES_PUBLICAS and len(k) >= 16:      # una clave de .env demasiado corta se falsifica fácil: no se usa
            return k
        return _clave_en_archivo(self.data_dir / "secret.key")

    @property
    def secret_key_origin(self):
        """'env' si viene de .env, 'archivo' si la genero el portal."""
        k = os.getenv("SECRET_KEY", "").strip()
        return "env" if k and k not in _CLAVES_PUBLICAS and len(k) >= 16 else "archivo"

    @property
    def login_max_fails(self):
        """LOGIN_MAX_FAILS: intentos fallidos seguidos antes de bloquear el ingreso de ese correo (por defecto 5)."""
        try:
            return max(1, int(os.getenv("LOGIN_MAX_FAILS", "5")))
        except ValueError:
            return 5

    @property
    def login_lock_minutes(self):
        """LOGIN_LOCK_MINUTES: cuanto dura el bloqueo (por defecto 15 minutos)."""
        try:
            return max(1, int(os.getenv("LOGIN_LOCK_MINUTES", "15")))
        except ValueError:
            return 15

    @property
    def token_hours(self):
        return int(os.getenv("TOKEN_HOURS", "10"))

    @property
    def data_dir(self):
        return Path(os.getenv("DATA_DIR", BASE / "data"))

    @property
    def docs_root(self):
        return Path(os.getenv("DOCS_ROOT", BASE / "docs_prueba"))

    @property
    def read_only(self):
        """READ_ONLY=1: se puede simular y pedir, pero no aplicar cambios (para probar con datos reales sin riesgo)."""
        return os.getenv("READ_ONLY", "").strip().lower() in ("1", "true", "si", "sí", "on")

    @property
    def ignore_locks(self):
        """IGNORE_LOCKS=1: no tratar como 'abierto por otra persona' a los archivos con marca de bloqueo. Solo para
        copias de prueba, donde esas marcas quedaron de cuando se copiaron. En el servidor real dejarlo apagado."""
        return os.getenv("IGNORE_LOCKS", "").strip().lower() in ("1", "true", "si", "sí", "on")

    @property
    def magnus_export(self):
        """MAGNUS_EXPORT: planilla (.xlsx/.xls/.ods/.csv) con los artículos que exporta Magnus, o una carpeta donde se
        deja esa exportación (se usa la más nueva). Vacío = el control contra Magnus no está configurado."""
        return os.getenv("MAGNUS_EXPORT", "").strip().strip('"')

    @property
    def magnus_col_codigo(self):
        """MAGNUS_COL_CODIGO: nombre del encabezado (o letra de columna) del código en la exportación. Vacío = se detecta."""
        return os.getenv("MAGNUS_COL_CODIGO", "").strip()

    @property
    def magnus_col_desc(self):
        """MAGNUS_COL_DESC: ídem para la descripción."""
        return os.getenv("MAGNUS_COL_DESC", "").strip()

    @property
    def magnus_dir(self):
        return self.data_dir / "magnus"

    # ---------------- Cronos · pedidos de Magnus (ver magnus_pedidos.py)
    @property
    def magnus_pedidos(self):
        """MAGNUS_PEDIDOS: archivo (.xlsx/.csv) con la vista de pedidos de Magnus (Vista Pedidos.xlsx), o una carpeta donde
        se deja (se usa el más nuevo). Es la fuente mientras no haya conexión directa a la base."""
        return os.getenv("MAGNUS_PEDIDOS", "").strip().strip('"')

    @property
    def magnus_listado(self):
        """MAGNUS_LISTADO: (opcional) exportación «Listado de artículos pedidos» de Magnus (CSV). Aporta el número de
        pedido que usa Ingeniería (Ped/Dev) y la Línea de cada artículo, que la vista todavía no trae."""
        return os.getenv("MAGNUS_LISTADO", "").strip().strip('"')

    @property
    def magnus_sql_conn(self):
        """MAGNUS_SQL_CONN: cadena de conexión ODBC a la base de Magnus, con un usuario que SOLO pueda leer la vista. Es una
        clave: va únicamente en .env, nunca en el código ni en un documento. Vacío = no se usa la conexión directa."""
        return os.getenv("MAGNUS_SQL_CONN", "").strip()

    @property
    def magnus_sql_vista(self):
        return os.getenv("MAGNUS_SQL_VISTA", "dbo.vw_Servelec_PedidosVenta_Detalle").strip()

    @property
    def magnus_estados(self):
        """MAGNUS_ESTADOS=Confirmado;otro  Estados del pedido que entran al portal. «Confirmado» es el verde de Magnus."""
        return [x.strip() for x in os.getenv("MAGNUS_ESTADOS", "Confirmado").split(";") if x.strip()]

    @property
    def magnus_comprobantes(self):
        """MAGNUS_COMPROBANTES=41-50,450,452-455  Códigos de comprobante que entran (pedidos de producto). Quedan afuera, por
        ejemplo, 67 (servicio post venta) y 480 (pedido interno): se pueden sumar acá."""
        txt = os.getenv("MAGNUS_COMPROBANTES", "41-50,450,452-455")
        out = set()
        for parte in txt.replace(";", ",").split(","):
            parte = parte.strip()
            if not parte:
                continue
            try:
                if "-" in parte:
                    a, b = parte.split("-", 1)
                    out.update(range(int(a), int(b) + 1))
                else:
                    out.add(int(parte))
            except ValueError:
                continue
        return out

    @property
    def magnus_ignorar(self):
        """MAGNUS_IGNORAR=SERV.TEC*;GASENVIO*  Renglones que no son equipos de Ingeniería (servicio técnico, envío, celdas,
        repuestos). Se escriben con * como comodín y no se crean como equipo."""
        txt = os.getenv("MAGNUS_IGNORAR", "SERV.TEC*;GASENVIO*;CS2-*;RDTREP*")
        return [x.strip() for x in txt.split(";") if x.strip()]

    @property
    def magnus_desde(self):
        """MAGNUS_DESDE=AAAA-MM-DD  Solo entran pedidos con fecha de pedido desde ese día (los más viejos ya se trabajaron en la planilla).
        Vacío = todos los que estén en el estado y comprobante que corresponden."""
        v = os.getenv("MAGNUS_DESDE", "").strip()
        return v if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else ""

    @property
    def magnus_lineas_ignorar(self):
        """MAGNUS_LINEAS_IGNORAR=0;25;499  Líneas de Magnus que no son equipos de Ingeniería (servicio técnico, lotes de repuestos, envíos,
        celdas, convertidores). Solo se aplica cuando se conoce la Línea del artículo."""
        txt = os.getenv("MAGNUS_LINEAS_IGNORAR", "0;25;499;590;591;592;709")
        return {x.strip() for x in txt.split(";") if x.strip()}

    @property
    def magnus_refresh(self):
        """MAGNUS_REFRESH=minutos  Cada cuánto el portal lee Magnus solo, en segundo plano. 0 = apagado (por defecto); se puede leer a mano
        desde Cronos, o programarlo con n8n. En el servidor: 15."""
        try:
            return max(0, int(os.getenv("MAGNUS_REFRESH", "0")))
        except ValueError:
            return 0

    @property
    def magnus_grupo(self):
        """MAGNUS_GRUPO: nombre del grupo de Cronos donde se crean los proyectos que vienen de Magnus."""
        return os.getenv("MAGNUS_GRUPO", "Ingeniería de producto").strip() or "Ingeniería de producto"

    @property
    def magnus_lineas_tipo(self):
        """MAGNUS_LINEAS_TIPO=3=banco;11=transformador  Línea del artículo en Magnus → tipo de equipo. Lo que no figura acá no
        se sugiere (se elige a mano). Las de fábrica salen de comparar el listado de Magnus con la planilla de Ingeniería."""
        base = {"3": "banco",
                "10": "transformador", "11": "transformador", "13": "transformador", "15": "transformador", "17": "transformador",
                "18": "transformador", "19": "transformador", "20": "transformador", "22": "transformador",
                "1": "equipo", "2": "equipo", "5": "equipo", "30": "equipo", "35": "equipo", "45": "equipo", "55": "equipo"}
        for parte in os.getenv("MAGNUS_LINEAS_TIPO", "").split(";"):
            if "=" in parte:
                k, v = parte.split("=", 1)
                if k.strip() and v.strip():
                    base[k.strip()] = v.strip().lower()
        return base

    @property
    def allow_content_loss(self):
        """PERMITIR_PERDIDA_XLSX=1: guardar un .xlsx aunque se pierdan imagenes, formas, graficos o tablas dinamicas que
        la libreria no sabe conservar. Apagado por defecto: ese archivo queda sin tocar y se avisa en el pedido."""
        return os.getenv("PERMITIR_PERDIDA_XLSX", "").strip().lower() in ("1", "true", "si", "sí", "on")

    @property
    def scan_ttl(self):
        """SCAN_TTL=segundos  Cuanto se reusa el recorrido de las carpetas en buscar y en el catalogo (por defecto 300; pasado ese tiempo se rehace por detras, ver SCAN_STALE).
        0 = recorrer en cada consulta. Los cambios y las simulaciones siempre recorren de nuevo.
        Con SCAN_REFRESH activo vale al menos el doble de SCAN_REFRESH (si no, el recorrido en segundo plano no serviria)."""
        try:
            ttl = max(0, int(os.getenv("SCAN_TTL", "300")))
        except ValueError:
            ttl = 300
        return max(ttl, 2 * self.scan_refresh) if ttl and self.scan_refresh else ttl

    @property
    def aprobar_segundo_plano(self):
        """APROBAR_SEGUNDO_PLANO=1 (por defecto)  Aprobar un pedido NO espera a que termine: el portal contesta enseguida («ejecutando»), aplica los cambios
        por detras con su barra de progreso y la pantalla del pedido se actualiza sola. Antes la aprobacion era una sola peticion del navegador: con Z: por la
        VPN un pedido tardaba decenas de minutos y la conexion se cortaba (se veia como un fallo aunque el servidor siguiera). Con 0 espera hasta el final."""
        return os.getenv("APROBAR_SEGUNDO_PLANO", "1").strip().lower() not in ("0", "false", "no", "off")

    @property
    def pedido_hilos(self):
        """PEDIDO_HILOS=n (por defecto 3, de 1 a 8)  Archivos que se modifican a la vez al aplicar un pedido (la espera de la red es lo que mas tarda). 1 = de a uno."""
        try:
            return max(1, min(8, int(os.getenv("PEDIDO_HILOS", "3"))))
        except ValueError:
            return 3

    @property
    def scan_stale(self):
        """SCAN_STALE=1 (por defecto)  Las consultas de lectura (ver que se cambiaria, buscar, sugerencias) usan SIEMPRE el ultimo recorrido de Z: que el portal conoce,
        aunque ya haya vencido, y lo rehacen por detras. Asi no esperan minutos un recorrido completo (por la VPN). Con 0, una consulta con el recorrido vencido
        espera uno nuevo (como antes)."""
        return os.getenv("SCAN_STALE", "1").strip().lower() not in ("0", "false", "no", "off")

    @property
    def scan_refresh(self):
        """SCAN_REFRESH=segundos  Cada cuanto el portal recorre las carpetas solo, en segundo plano, para que las busquedas
        respondan enseguida. 0 = apagado (por defecto). En el servidor de la empresa: 300 (cada 5 minutos)."""
        try:
            return max(0, int(os.getenv("SCAN_REFRESH", "0")))
        except ValueError:
            return 0

    @property
    def exclude_dirs(self):
        """EXCLUDE_DIRS=nombre;nombre2  Carpetas (por nombre) que no se recorren: software, documentacion HTML, etc."""
        return {x.strip().lower() for x in os.getenv("EXCLUDE_DIRS", "").split(";") if x.strip()}

    @property
    def extra_roots(self):
        """EXTRA_ROOTS=nombre=ruta;nombre2=ruta2  Carpetas fuera de DOCS_ROOT a las que apuntan accesos directos."""
        out = []
        for part in os.getenv("EXTRA_ROOTS", "").split(";"):
            if "=" in part:
                name, path = part.split("=", 1)
                if name.strip() and path.strip():
                    out.append((name.strip(), Path(path.strip())))
        return out

    @property
    def link_map(self):
        """LINK_MAP=origen=destino;...  Como se llama el servidor "visto desde el acceso directo" y donde esta en
        esta computadora. Ej: Z:\\Doc_Productos=C:\\servport\\docs_prueba"""
        out = []
        for part in os.getenv("LINK_MAP", "").split(";"):
            if "=" in part:
                a, b = part.split("=", 1)
                if a.strip() and b.strip():
                    out.append((a.strip(), b.strip()))
        return out

    @property
    def n8n_url(self):
        """N8N_WEBHOOK_URL: a donde el portal avisa lo que pasa (pedidos, codigos...). Vacio = no avisa."""
        return os.getenv("N8N_WEBHOOK_URL", "").strip()

    @property
    def n8n_secret(self):
        """N8N_WEBHOOK_SECRET: clave compartida; se envia en el encabezado X-Portal-Token para que n8n confirme que el aviso es del portal."""
        return os.getenv("N8N_WEBHOOK_SECRET", "").strip()

    @property
    def n8n_delay(self):
        try:
            return max(0.0, float(os.getenv("N8N_DELAY", "1.5")))
        except ValueError:
            return 1.5

    @property
    def portal_url(self):
        """PORTAL_URL: direccion del portal que se incluye en los avisos para armar enlaces. Sin barra final."""
        return os.getenv("PORTAL_URL", "http://127.0.0.1:8000").strip().rstrip("/")

    @property
    def google_credenciales(self):
        """GOOGLE_CREDENCIALES: ruta del archivo .json de la cuenta de servicio de Google (guardado FUERA del repo). Vacío = sin Google."""
        return os.getenv("GOOGLE_CREDENCIALES", "").strip()

    @property
    def google_escribir(self):
        """GOOGLE_ESCRIBIR=1 permite editar planillas de Google, y solo desde una aprobación humana. Por defecto: solo lectura."""
        return os.getenv("GOOGLE_ESCRIBIR", "").strip() == "1"

    @property
    def google_unidad(self):
        """GOOGLE_UNIDAD: nombre de la unidad compartida de Google Drive con las listas (por defecto Doc_Productos)."""
        return os.getenv("GOOGLE_UNIDAD", "").strip() or "Doc_Productos"

    @property
    def google_drive_completo(self):
        """GOOGLE_DRIVE_COMPLETO=0: del Drive solo entran al índice las planillas con acceso directo en Z:. Por defecto entra toda la unidad (carpeta @Drive)."""
        return os.getenv("GOOGLE_DRIVE_COMPLETO", "").strip() != "0"

    @property
    def google_indice(self):
        """GOOGLE_INDICE=0 deja las planillas de Google Sheets fuera del índice de búsqueda (por defecto entran si hay credenciales)."""
        return os.getenv("GOOGLE_INDICE", "").strip() != "0"

    @property
    def n8n_agentes_url(self):
        """N8N_AGENTES_URL: dirección del webhook del flujo multi-agente de n8n (workflows/servport-agentes.json). Vacío = sin agentes."""
        return os.getenv("N8N_AGENTES_URL", "").strip()

    @property
    def n8n_agentes_secret(self):
        """N8N_AGENTES_SECRET: clave que el portal manda en el encabezado X-Portal-Token al webhook de agentes."""
        return os.getenv("N8N_AGENTES_SECRET", "").strip()

    @property
    def magnus_estados_azul(self):
        """MAGNUS_ESTADOS_AZUL=Abierto  Estado(s) del pedido en Magnus que equivalen al «azul» (pedido abierto, en producción). El nombre exacto se
        confirma mirando la lista «estados que ve el portal» en la pantalla Producción (si no coincide, el envío a Producción no encuentra nada)."""
        return [x.strip() for x in os.getenv("MAGNUS_ESTADOS_AZUL", "Abierto").split(";") if x.strip()]

    @property
    def produccion_modo(self):
        """PRODUCCION_MODO=prueba|real  En «prueba» el mail va SOLO a PRODUCCION_EMAIL_PRUEBA y no se marca nada como enviado. Por defecto: prueba."""
        return "real" if os.getenv("PRODUCCION_MODO", "prueba").strip().lower() == "real" else "prueba"

    @property
    def produccion_email_destino(self):
        """PRODUCCION_EMAIL_DESTINO=a@servelec.com.ar;b@servelec.com.ar  A quién le llegan los pedidos que pasan a azul (modo real)."""
        return [x.strip() for x in os.getenv("PRODUCCION_EMAIL_DESTINO", "").replace(",", ";").split(";") if "@" in x]

    @property
    def produccion_email_prueba(self):
        """PRODUCCION_EMAIL_PRUEBA=  Dirección que recibe los mails en modo prueba (y la copia de control)."""
        return os.getenv("PRODUCCION_EMAIL_PRUEBA", "").strip()

    @property
    def produccion_max_por_envio(self):
        """PRODUCCION_MAX_POR_ENVIO=20  Máximo de pedidos por mail (el resto sale en el próximo envío): evita mails gigantes si hay muchos."""
        try:
            return max(1, min(100, int(os.getenv("PRODUCCION_MAX_POR_ENVIO", "20"))))
        except ValueError:
            return 20

    @property
    def pase_plazo_dias(self):
        """PASE_AZUL_PLAZO_DIAS: plazo (en días) que se propone a Abastecimiento para codificar en Magnus lo que está en amarillo."""
        try:
            return max(1, int(os.getenv("PASE_AZUL_PLAZO_DIAS", "7")))
        except ValueError:
            return 7

    # ---------------- Facturación (ver facturacion.py)
    @property
    def facturas_root(self):
        """FACTURAS_ROOT: carpeta con las facturas de proveedores (una subcarpeta por mes). Vacío = la sección Facturación avisa que falta configurarla."""
        return os.getenv("FACTURAS_ROOT", "").strip().strip('"')

    @property
    def fact_hilos(self):
        """FACT_HILOS=n (por defecto 3, de 1 a 6)  Facturas que se leen a la vez."""
        try:
            return max(1, min(6, int(os.getenv("FACT_HILOS", "3"))))
        except ValueError:
            return 3

    @property
    def fact_segundo_plano(self):
        """FACT_SEGUNDO_PLANO=1 (por defecto)  La lectura de facturas corre por detrás, con barra de progreso. 0 = esperar hasta el final (solo para pruebas)."""
        return os.getenv("FACT_SEGUNDO_PLANO", "1").strip().lower() not in ("0", "false", "no", "off")

    @property
    def db_path(self):
        return self.data_dir / "portal.db"

    @property
    def backup_dir(self):
        return self.data_dir / "respaldos"

    @property
    def papelera_dir(self):
        """PAPELERA_DIR=ruta  Papelera del portal: a donde va lo que la limpieza borra (archivos con mas de 10 años en carpetas
        obsoletas). Una unidad de red no tiene Papelera de Windows, asi que borrar ahi seria definitivo: el portal los guarda aca,
        con su ruta original, y la limpieza se puede deshacer. Por defecto, dentro de la carpeta de datos del portal."""
        return Path(os.getenv("PAPELERA_DIR", "").strip() or (self.data_dir / "papelera"))

    @property
    def limpiezas_dir(self):
        """Registro de cada limpieza ejecutada (que se movio y a donde): permite deshacerla."""
        return self.data_dir / "limpiezas"


settings = Settings()
