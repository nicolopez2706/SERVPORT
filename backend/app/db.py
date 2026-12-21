import re
import sqlite3
from .config import settings

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def asignaciones(campos):
    """'col1=?, col2=?' para un UPDATE armado con los nombres de un dict. Los NOMBRES de columna se validan (solo letras, números y
    guion bajo): nunca llegan de afuera, pero así una columna mal escrita no puede convertirse en SQL. Los VALORES van siempre con «?»."""
    nombres = list(campos)
    for k in nombres:
        if not (isinstance(k, str) and _IDENT.fullmatch(k)):
            raise ValueError(f"nombre de columna no válido: {k!r}")
    return ", ".join(f"{k}=?" for k in nombres)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  role TEXT NOT NULL,
  pw_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  must_change INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS login_fail (
  email TEXT NOT NULL,
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_login_fail ON login_fail(email, at);
CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL,
  status TEXT NOT NULL,
  params TEXT NOT NULL,
  sim TEXT,
  result TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  decided_by TEXT,
  decided_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL,
  at TEXT NOT NULL,
  by TEXT NOT NULL,
  text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  by TEXT NOT NULL,
  action TEXT NOT NULL,
  target TEXT,
  detail TEXT
);
CREATE TABLE IF NOT EXISTS catalog (
  code TEXT PRIMARY KEY,
  desc TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT '',
  alts TEXT NOT NULL DEFAULT '[]',
  created_by TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  what TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'abierta',
  by TEXT NOT NULL,
  at TEXT NOT NULL,
  code TEXT,
  resolved_by TEXT,
  resolved_at TEXT,
  note TEXT
);
CREATE TABLE IF NOT EXISTS conv (
  key TEXT PRIMARY KEY,
  factor REAL NOT NULL,
  note TEXT,
  by TEXT,
  at TEXT
);
-- Revisiones y obsoletos: casos de archivos parecidos que una persona decidió dejar como están («Mantener todos»).
-- La clave incluye fecha y tamaño de cada archivo: si alguno cambia, el caso vuelve a aparecer.
CREATE TABLE IF NOT EXISTS limpieza_ignorados (
  clave TEXT PRIMARY KEY,
  por TEXT NOT NULL,
  cuando TEXT NOT NULL,
  detalle TEXT NOT NULL DEFAULT ''
);

-- ================= Cronos: grupos de trabajo, proyectos, tareas y tiempos =================
CREATE TABLE IF NOT EXISTS cr_grupos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL UNIQUE COLLATE NOCASE,
  descripcion TEXT NOT NULL DEFAULT '',
  area TEXT NOT NULL DEFAULT 'ingenieria',
  archivado INTEGER NOT NULL DEFAULT 0,
  creado_por TEXT NOT NULL,
  creado_en TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cr_miembros (
  grupo_id INTEGER NOT NULL REFERENCES cr_grupos(id),
  email TEXT NOT NULL,
  lider INTEGER NOT NULL DEFAULT 0,
  agregado_por TEXT NOT NULL,
  agregado_en TEXT NOT NULL,
  PRIMARY KEY (grupo_id, email)
);
CREATE TABLE IF NOT EXISTS cr_proyectos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  grupo_id INTEGER NOT NULL REFERENCES cr_grupos(id),
  nombre TEXT NOT NULL,
  descripcion TEXT NOT NULL DEFAULT '',
  cliente TEXT NOT NULL DEFAULT '',
  estado TEXT NOT NULL DEFAULT 'planificado',
  vence TEXT,
  tarifa REAL,
  creado_por TEXT NOT NULL,
  creado_en TEXT NOT NULL,
  actualizado_en TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cr_tareas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  proyecto_id INTEGER NOT NULL REFERENCES cr_proyectos(id),
  titulo TEXT NOT NULL,
  descripcion TEXT NOT NULL DEFAULT '',
  estado TEXT NOT NULL DEFAULT 'pendiente',
  prioridad TEXT NOT NULL DEFAULT 'media',
  responsable TEXT,
  vence TEXT,
  estimado_h REAL,
  creado_por TEXT NOT NULL,
  creado_en TEXT NOT NULL,
  actualizado_en TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cr_registros (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tarea_id INTEGER NOT NULL REFERENCES cr_tareas(id),
  email TEXT NOT NULL,
  inicio TEXT NOT NULL,
  fin TEXT,
  nota TEXT NOT NULL DEFAULT '',
  origen TEXT NOT NULL DEFAULT 'cronometro',
  editado INTEGER NOT NULL DEFAULT 0,
  eliminado INTEGER NOT NULL DEFAULT 0,
  creado_en TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_cr_reg_tarea ON cr_registros(tarea_id);
CREATE INDEX IF NOT EXISTS ix_cr_reg_email ON cr_registros(email, inicio);
-- una sola persona no puede tener dos cronómetros corriendo a la vez
CREATE UNIQUE INDEX IF NOT EXISTS ux_cr_corriendo ON cr_registros(email) WHERE fin IS NULL AND eliminado = 0;
CREATE TABLE IF NOT EXISTS cr_derivaciones (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tarea_id INTEGER NOT NULL REFERENCES cr_tareas(id),
  de TEXT,
  para TEXT NOT NULL,
  por TEXT NOT NULL,
  en TEXT NOT NULL,
  nota TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS cr_valores (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL,
  valor REAL NOT NULL,
  desde TEXT NOT NULL,
  cargado_por TEXT NOT NULL,
  cargado_en TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_cr_valores ON cr_valores(email, desde);
CREATE TABLE IF NOT EXISTS cr_permisos (
  email TEXT PRIMARY KEY,
  hasta TEXT,
  otorgado_por TEXT NOT NULL,
  otorgado_en TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cr_supervisores (
  email TEXT PRIMARY KEY,
  otorgado_por TEXT NOT NULL,
  otorgado_en TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cr_auditoria (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  en TEXT NOT NULL,
  por TEXT NOT NULL,
  accion TEXT NOT NULL,
  entidad TEXT NOT NULL,
  entidad_id INTEGER,
  persona TEXT,
  grupo_id INTEGER,
  proyecto_id INTEGER,
  tarea_id INTEGER,
  antes TEXT,
  despues TEXT,
  motivo TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_cr_aud ON cr_auditoria(en);
-- Tareas que se repiten: «mensual» (todos los meses, p. ej. Administración) o «proyecto» (se cargan en cada proyecto nuevo del grupo)
CREATE TABLE IF NOT EXISTS cr_plantillas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  grupo_id INTEGER NOT NULL REFERENCES cr_grupos(id),
  tipo TEXT NOT NULL,
  titulo TEXT NOT NULL,
  descripcion TEXT NOT NULL DEFAULT '',
  responsable TEXT,
  prioridad TEXT NOT NULL DEFAULT 'media',
  estimado_h REAL,
  dia INTEGER,
  orden INTEGER NOT NULL DEFAULT 0,
  desde_mes TEXT,
  hasta_mes TEXT,
  activa INTEGER NOT NULL DEFAULT 1,
  creado_por TEXT NOT NULL,
  creado_en TEXT NOT NULL,
  actualizado_en TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_cr_plant ON cr_plantillas(grupo_id, tipo);

-- Cronos · pedidos de Magnus: un pedido es un proyecto; cada renglón de ingeniería es un equipo, de un tipo, con sus tareas
CREATE TABLE IF NOT EXISTS cr_equipos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  proyecto_id INTEGER NOT NULL REFERENCES cr_proyectos(id),
  renglon INTEGER NOT NULL,
  codigo TEXT NOT NULL,
  descripcion TEXT NOT NULL DEFAULT '',
  cantidad REAL,
  tipo TEXT,
  tipo_sugerido TEXT,
  tipo_motivo TEXT NOT NULL DEFAULT '',
  linea TEXT,
  linea_desc TEXT,
  descartado INTEGER NOT NULL DEFAULT 0,
  origen TEXT NOT NULL DEFAULT 'manual',
  creado_por TEXT NOT NULL,
  creado_en TEXT NOT NULL,
  actualizado_en TEXT NOT NULL,
  UNIQUE (proyecto_id, renglon)
);
CREATE INDEX IF NOT EXISTS ix_cr_equipos_proy ON cr_equipos(proyecto_id);
-- Las tareas prearmadas de cada tipo (ver plantillas_equipo.py); se cargan una vez y después se pueden ajustar
CREATE TABLE IF NOT EXISTS cr_plantillas_equipo (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tipo TEXT NOT NULL,
  numero TEXT NOT NULL,
  nombre TEXT NOT NULL,
  orden INTEGER NOT NULL DEFAULT 0,
  activa INTEGER NOT NULL DEFAULT 1,
  UNIQUE (tipo, numero)
);
-- Registro de cada vez que se leyeron los pedidos de Magnus (a mano o programado)
CREATE TABLE IF NOT EXISTS cr_sync (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  en TEXT NOT NULL,
  por TEXT NOT NULL,
  origen TEXT NOT NULL,
  simulado INTEGER NOT NULL DEFAULT 0,
  ok INTEGER NOT NULL DEFAULT 1,
  resumen TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS pase_azul (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  interno INTEGER NOT NULL,
  numero TEXT NOT NULL DEFAULT '',
  cliente TEXT NOT NULL DEFAULT '',
  estado TEXT NOT NULL,
  pase TEXT NOT NULL DEFAULT '',
  firma TEXT NOT NULL DEFAULT '',
  propuesta TEXT NOT NULL DEFAULT '{}',
  creado TEXT NOT NULL,
  creado_por TEXT NOT NULL DEFAULT '',
  decidido TEXT,
  decidido_por TEXT,
  nota TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS pase_azul_interno ON pase_azul(interno, id);
CREATE TABLE IF NOT EXISTS derivaciones (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  area TEXT NOT NULL,
  via TEXT NOT NULL,
  de_email TEXT NOT NULL,
  de_nombre TEXT NOT NULL DEFAULT '',
  mensaje TEXT NOT NULL,
  contexto TEXT NOT NULL DEFAULT '',
  origen TEXT NOT NULL DEFAULT 'asistente',
  estado TEXT NOT NULL DEFAULT 'pendiente',
  creado TEXT NOT NULL,
  atendido TEXT,
  atendido_por TEXT,
  nota TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS derivaciones_area ON derivaciones(area, id);
CREATE TABLE IF NOT EXISTS produccion_envios (
  interno INTEGER PRIMARY KEY,
  numero TEXT NOT NULL DEFAULT '',
  cliente TEXT NOT NULL DEFAULT '',
  estado TEXT NOT NULL,
  lote TEXT NOT NULL DEFAULT '',
  registrado TEXT NOT NULL,
  por TEXT NOT NULL DEFAULT '',
  detalle TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS agentes (
  nombre TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  descripcion TEXT NOT NULL DEFAULT '',
  scopes TEXT NOT NULL DEFAULT '[]',
  activo INTEGER NOT NULL DEFAULT 1,
  creado TEXT NOT NULL,
  ultimo_uso TEXT
);
CREATE TABLE IF NOT EXISTS agente_propuestas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agente TEXT NOT NULL,
  tipo TEXT NOT NULL,
  clave TEXT NOT NULL UNIQUE,
  datos TEXT NOT NULL DEFAULT '{}',
  estado TEXT NOT NULL DEFAULT 'pendiente',
  creado TEXT NOT NULL,
  decidido TEXT,
  decidido_por TEXT,
  nota TEXT NOT NULL DEFAULT '',
  resultado TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS lexa_memoria (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL,
  texto TEXT NOT NULL,
  creado TEXT NOT NULL,
  UNIQUE(email, texto)
);
CREATE INDEX IF NOT EXISTS lexa_memoria_email ON lexa_memoria(email);
-- Borrado de datos (solo Sistemas, siempre con un PIN propio de cada persona). El PIN se guarda cifrado, nunca en un archivo.
CREATE TABLE IF NOT EXISTS borrado_pin (
  email TEXT PRIMARY KEY,
  pin_hash TEXT NOT NULL,
  creado TEXT NOT NULL,
  cambiado TEXT,
  fallos INTEGER NOT NULL DEFAULT 0,
  bloqueado_hasta TEXT
);
-- Constancia de cada borrado y de cada PIN equivocado o cambiado: ninguna pantalla ni ruta del portal la borra.
-- Guarda quién, cuándo, qué y cuántos (con los filtros usados), nunca el contenido de lo borrado.
CREATE TABLE IF NOT EXISTS borrado_registro (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  by TEXT NOT NULL,
  accion TEXT NOT NULL,
  categoria TEXT NOT NULL DEFAULT '',
  cantidad INTEGER NOT NULL DEFAULT 0,
  filtros TEXT NOT NULL DEFAULT '{}',
  detalle TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS lexa_ajustes (
  email TEXT PRIMARY KEY,
  memoria INTEGER NOT NULL DEFAULT 1
);
"""


def connect():
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(settings.db_path, timeout=15)      # si otra operación está escribiendo, espera en vez de fallar
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db():
    con = connect()
    con.executescript(SCHEMA)
    # Bases creadas antes de esta version: agregar lo que falta (sin tocar los datos existentes).
    cols = {r["name"] for r in con.execute("PRAGMA table_info(users)")}
    if "must_change" not in cols:
        con.execute("ALTER TABLE users ADD COLUMN must_change INTEGER NOT NULL DEFAULT 0")
    # Cronos: el «mes» de un proyecto mensual (AAAA-MM) y la tarea fija de la que salió cada tarea
    cols = {r["name"] for r in con.execute("PRAGMA table_info(cr_proyectos)")}
    if "mes" not in cols:
        con.execute("ALTER TABLE cr_proyectos ADD COLUMN mes TEXT")
    # Cronos: el área de cada grupo (los que ya existían eran de Ingeniería)
    cols = {r["name"] for r in con.execute("PRAGMA table_info(cr_grupos)")}
    if "area" not in cols:
        con.execute("ALTER TABLE cr_grupos ADD COLUMN area TEXT NOT NULL DEFAULT 'ingenieria'")
    cols = {r["name"] for r in con.execute("PRAGMA table_info(cr_tareas)")}
    if "plantilla_id" not in cols:
        con.execute("ALTER TABLE cr_tareas ADD COLUMN plantilla_id INTEGER")
    # Cronos · Magnus: el pedido de origen del proyecto, y el equipo / subtarea / plantilla de cada tarea
    cols = {r["name"] for r in con.execute("PRAGMA table_info(cr_proyectos)")}
    for nombre, definicion in (("origen", "TEXT NOT NULL DEFAULT 'manual'"), ("magnus_interno", "INTEGER"), ("magnus_pedido", "TEXT"),
                               ("magnus_comprobante", "INTEGER"), ("magnus_estado", "TEXT"), ("magnus_entrega", "TEXT"),
                               ("magnus_sync", "TEXT")):
        if nombre not in cols:
            con.execute(f"ALTER TABLE cr_proyectos ADD COLUMN {nombre} {definicion}")
    cols = {r["name"] for r in con.execute("PRAGMA table_info(cr_tareas)")}
    for nombre, definicion in (("equipo_id", "INTEGER"), ("padre_id", "INTEGER"), ("numero", "TEXT"), ("plantilla_equipo_id", "INTEGER")):
        if nombre not in cols:
            con.execute(f"ALTER TABLE cr_tareas ADD COLUMN {nombre} {definicion}")
    # un pedido de Magnus = un solo proyecto; una sola copia de cada tarea prearmada por equipo (aunque dos lecturas coincidan)
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_cr_magnus ON cr_proyectos(magnus_interno) WHERE magnus_interno IS NOT NULL")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_cr_tarea_equipo ON cr_tareas(equipo_id, plantilla_equipo_id) "
                "WHERE equipo_id IS NOT NULL AND plantilla_equipo_id IS NOT NULL")
    con.execute("CREATE INDEX IF NOT EXISTS ix_cr_tareas_equipo ON cr_tareas(equipo_id)")
    # las listas de tareas por tipo se cargan una vez; lo que ya está en la base no se pisa
    from .plantillas_equipo import PLANTILLAS
    for tipo, filas in PLANTILLAS.items():
        for orden, (numero, nombre) in enumerate(filas, 1):
            con.execute("INSERT OR IGNORE INTO cr_plantillas_equipo(tipo,numero,nombre,orden) VALUES(?,?,?,?)", (tipo, numero, nombre, orden))
    # un solo «mes» por grupo, y una sola copia de cada tarea fija por proyecto (aunque dos pedidos lleguen a la vez)
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_cr_mes ON cr_proyectos(grupo_id, mes) WHERE mes IS NOT NULL")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_cr_plant_tarea ON cr_tareas(proyecto_id, plantilla_id) WHERE plantilla_id IS NOT NULL")
    from .facturacion import SCHEMA as facturacion
    con.executescript(facturacion)
    con.commit()
    con.close()
