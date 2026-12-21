"""Números e inconsistencias de las carpetas de producto de Z: (Doc_Productos). SOLO LECTURA.

Responde preguntas como «¿qué porcentaje de las carpetas tiene filas en naranja?» o «¿qué inconsistencias hay en Z?». Recorrer todas las
carpetas lleva minutos (es una unidad de red), así que:
  * el recorrido corre en SEGUNDO PLANO y su resultado se guarda en DATA_DIR/z_resumen.json (sobrevive a reinicios);
  * lo que se pregunta se contesta con el último resultado, diciendo de cuándo es; si tiene más de Z_RESUMEN_HORAS (24 h) o no hay, se
    lanza un recorrido nuevo (uno solo a la vez, y no más de uno cada 15 minutos aunque falle);
  * lo calcula el portal, no el modelo de lenguaje: los agentes y el Asistente solo repiten las cifras que devuelve este módulo.
Nada de acá modifica una carpeta o un archivo de Z: ni de S:. No depende de FastAPI: se prueba solo (tests/test_zstats.py)."""
import json
import os
import queue
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

from . import codificacion, ldm, progreso
from .config import settings
from .permissions import require

MAX_SEGUNDOS = 60 * 60            # un recorrido que pasa de una hora se corta y queda marcado como incompleto
ESPERA_REINTENTO = 15 * 60
TIPOS = {
    "sin_lista": "Carpeta sin lista de materiales (fuera de OBSOLETO)",
    "acceso_roto": "Acceso directo roto (no apunta a nada que exista)",
    "ilegible": "Lista que no se pudo leer o sin filas de datos",
    "solo_google": "Lista solo en Google Sheets que el portal todavía no puede leer (informativo)",
    "codigo_invalido": "Código de la carpeta inválido según el instructivo",
    "codigo_sin_regla": "Código de la carpeta que ningún instructivo cargado reconoce (informativo)",
    "duplicado": "Mismo código en más de una carpeta",
    "version": "Problema de versiones o revisiones (versión vieja fuera de OBSOLETO, misma versión repetida, copia local más vieja…)",
    "varias_listas": "Más de una lista vigente en la carpeta",
    "fila_naranja": "Carpetas con filas en NARANJA (ítems sin definir: trabajo de Ingeniería), con las filas (solo se lista si se pide este tipo)",
    "fila_amarilla": "Carpetas con filas en AMARILLO (insumos que Abastecimiento debe codificar), con las filas (solo se lista si se pide este tipo)",
}
TIPOS_DE_FILAS = {"fila_naranja": ("n", "naranja"), "fila_amarilla": ("a", "amarilla")}
_LOCK = threading.Lock()
_est = {"datos": None, "cargado": False, "en_curso": False, "progreso": (0, 0), "intento": 0.0, "error": ""}


def _ruta():
    return settings.data_dir / "z_resumen.json"


def _horas():
    try:
        return max(1.0, float(os.getenv("Z_RESUMEN_HORAS", "24")))
    except ValueError:
        return 24.0


def _auto():
    return os.getenv("Z_RESUMEN_AUTO", "1").strip() != "0"


def _cargar():
    with _LOCK:
        if _est["cargado"]:
            return
        _est["cargado"] = True
        try:
            _est["datos"] = json.loads(_ruta().read_text(encoding="utf-8"))
        except Exception:
            _est["datos"] = None


def _carpeta_visible(carpeta):
    """Ruta para pegar en el Explorador; un producto que solo está en Google Drive se muestra con su ruta dentro de la unidad."""
    rd = ldm._ruta_drive(carpeta)
    return f"Google Drive: {settings.google_unidad}/{rd}" if rd else str(carpeta)


def _registro(fam, nom, carpeta):
    try:
        f = ldm.escanear_producto(fam, nom, carpeta)
    except Exception as e:                                  # una carpeta rota no frena el recorrido
        f = {"estado": "ilegible", "pase": "", "filas": 0, "blanco": 0, "amarillo": 0, "naranja": 0, "otro": 0, "detalle": f"error inesperado: {type(e).__name__}", "otras_listas": 0}
    try:
        _, av = ldm.versiones_producto(carpeta)
    except Exception:
        av = []
    cod = ldm._codigo_de_carpeta(nom)
    chk = codificacion.leer(cod)
    arch_ruta = str(f.get("archivo") or "")
    es_google = arch_ruta.startswith("google:")
    arch = "Google Sheets" if es_google else Path(arch_ruta).name if arch_ruta else ""
    return {"fam": fam, "prod": nom, "est": f["estado"], "pase": f.get("pase", ""), "filas": f["filas"], "b": f["blanco"], "a": f["amarillo"],
            "n": f["naranja"], "o": f["otro"], "det": str(f.get("detalle", ""))[:160], "otras": f.get("otras_listas", 0), "av": [str(x)[:200] for x in av[:4]],
            "arch": arch[:160], "hoja": str(f.get("hoja") or "")[:60],
            "obs": [str(x)[:300] for x in (f.get("obsoletas") or [])[:12]],                   # carpetas obsoletas salteadas dentro del producto
            "carp": _carpeta_visible(carpeta)[:400], "ruta": arch_ruta[:400],        # rutas completas: para pegarlas en el Explorador y abrir rápido («google:<id>» si la lista vive en Google Sheets)
            "lin": [[x["fila"], x["color"][0], x["codigo"], x["detalle"], x["cantidad"], x["texto"]] for x in f.get("lineas", [])],      # n = naranja, a = amarillo
            "cod": cod, "clave": ldm._clave(cod), "cod_ok": bool(chk["valido"]), "cod_fam": chk["familia"] or "", "cod_err": "; ".join(chk["errores"][:2])[:160]}


def _timeout_item():
    """Segundos máximos por carpeta antes de darla por colgada (env Z_TIMEOUT_ITEM, por defecto 120)."""
    try:
        return max(5.0, float(os.environ.get("Z_TIMEOUT_ITEM", "120")))
    except ValueError:
        return 120.0


def _colgada(x, seg):
    fam, nom, _carpeta = x
    return {"fam": fam, "prod": nom, "carp": _carpeta_visible(_carpeta)[:400], "ruta": "", "est": "ilegible", "pase": "", "filas": 0, "b": 0, "a": 0, "n": 0, "o": 0, "det": f"tiempo agotado: la carpeta no respondió en {int(seg)} s", "otras": 0,
            "av": [], "arch": "", "hoja": "", "lin": [], "cod": ldm._codigo_de_carpeta(nom), "clave": ldm._clave(ldm._codigo_de_carpeta(nom)), "cod_ok": False, "cod_fam": "", "cod_err": ""}


def _leer_todo(prods, hilos, al_avanzar, parar, tmax):
    """Lee todas las carpetas con `hilos` hilos y devuelve (resultados en orden, cortado_por).

    A diferencia de ex.map, el avance cuenta las carpetas TERMINADAS (no las que van en orden), y una carpeta que no responde en
    `_timeout_item()` segundos se da por ilegible («tiempo agotado») y se pone otro hilo en su lugar, para que una lectura colgada
    de la unidad de red no frene el recorrido entero. Los hilos son daemon: un hilo colgado no impide cerrar el portal."""
    n = len(prods)
    cola = queue.Queue()
    for i, x in enumerate(prods):
        cola.put(i)
    res, corriendo, lock = [None] * n, {}, threading.Lock()
    alto = threading.Event()
    seg = _timeout_item()

    def trabajador():
        while not alto.is_set():
            try:
                i = cola.get_nowait()
            except queue.Empty:
                return
            with lock:
                corriendo[i] = time.time()
            r = None
            try:
                r = _registro(*prods[i])
            except BaseException as e:                       # no debería pasar (_registro ya atrapa), pero un hilo nunca muere en silencio
                r = _colgada(prods[i], 0) | {"det": f"error inesperado: {type(e).__name__}"}
            with lock:
                if i in corriendo:                           # si ya se dio por colgada, el resultado tardío se descarta
                    del corriendo[i]
                    res[i] = r

    def nuevo():
        threading.Thread(target=trabajador, daemon=True, name="zstats-lector").start()

    for _ in range(max(1, hilos)):
        nuevo()
    hechos_antes, cortado = 0, ""
    while True:
        time.sleep(0.5)
        ahora = time.time()
        with lock:
            for i, t in list(corriendo.items()):
                if ahora - t > seg:                           # colgada: se abandona y se reemplaza el hilo
                    del corriendo[i]
                    res[i] = _colgada(prods[i], seg)
                    nuevo()
            hechos = sum(1 for r in res if r is not None)
            ult = next((r for r in reversed(res) if r is not None), None)
        if hechos != hechos_antes:
            hechos_antes = hechos
            al_avanzar(hechos, ult)
        if hechos >= n:
            break
        if parar():
            cortado = "cancelado"
            break
        if ahora - tmax[0] > tmax[1]:
            cortado = "tiempo"
            break
    alto.set()
    return res, cortado


def escanear_ahora(raiz=None, limite=0):
    """Recorre las carpetas y guarda el resultado (bloquea hasta terminar: lo llama el segundo plano o las pruebas)."""
    raiz = raiz or settings.docs_root
    t0 = time.time()
    progreso.iniciar("zstats", "Recorrido de las listas de materiales", etapa="Buscando carpetas de producto en " + str(raiz), vista="listas-colores",
                     cancelable=True, permiso="zstats_refrescar")
    try:
        prods, _ = ldm._productos(raiz, "", parar=lambda: progreso.cancelada("zstats"))
    except progreso.Cancelada:
        progreso.marcar_cancelado("zstats")
        with _LOCK:
            _est["en_curso"] = False
        return _est["datos"]                                     # se conserva el recorrido anterior
    except BaseException as e:
        progreso.fallar("zstats", f"{type(e).__name__}: {e}")
        raise
    if limite:
        prods = prods[:limite]
    filas, incompleto, cancelado = [], False, False
    with _LOCK:
        _est["en_curso"], _est["progreso"], _est["error"] = True, (0, len(prods)), ""
    progreso.avanzar("zstats", hecho=0, total=len(prods), etapa="Leyendo las listas de cada carpeta")
    ldm.cache_reiniciar_contadores()
    try:
        ult_cache = [0]

        def al_avanzar(hechos, ult):
            progreso.avanzar("zstats", hecho=hechos, etapa=f"Leyendo {ult['fam'].split('/')[-1]}" if ult else "Leyendo las listas de cada carpeta")
            with _LOCK:
                _est["progreso"] = (hechos, len(prods))
            if hechos - ult_cache[0] >= 50:
                ult_cache[0] = hechos
                ldm.cache_guardar()                             # si el recorrido se corta o falla, lo leído hasta acá no se pierde
        try:
            res, cortado = _leer_todo(prods, ldm._hilos(), al_avanzar, lambda: progreso.cancelada("zstats"), (t0, MAX_SEGUNDOS))
        finally:
            ldm.cache_guardar()
        cancelado, incompleto = cortado == "cancelado", cortado == "tiempo"
        filas = [r for r in res if r is not None]
        if cancelado:                                           # no se pisa el último recorrido bueno con uno a medias
            progreso.marcar_cancelado("zstats")
            return _est["datos"]
        datos = {"version": 2, "raiz": str(raiz), "actualizado": time.strftime("%Y-%m-%dT%H:%M:%S"), "segundos": round(time.time() - t0, 1),
                 "incompleto": incompleto, "total_carpetas": len(prods), "productos": filas}
        tmp = _ruta().with_suffix(".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_ruta())
        with _LOCK:
            _est["datos"], _est["cargado"] = datos, True
        ldm.cache_guardar()
        cc = ldm.cache_contadores()
        leidas = sum(1 for r in filas if r["est"] == "leida")
        progreso.terminar("zstats", f"{leidas} de {len(filas)} carpetas con lista leída" + (f" · {cc['reusadas']} listas sin cambios reusadas, {cc['leidas']} leídas de nuevo" if cc["reusadas"] else "") + (" (recorrido cortado por tiempo)" if incompleto else ""))
        return datos
    except Exception as e:
        with _LOCK:
            _est["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        progreso.fallar("zstats", _est["error"])
        raise
    finally:
        with _LOCK:
            _est["en_curso"] = False


def _lanzar():
    """Arranca un recorrido en segundo plano si no hay uno en marcha. Devuelve True si arrancó."""
    with _LOCK:
        if _est["en_curso"] or not settings.docs_root.exists():
            return False
        _est["en_curso"], _est["intento"] = True, time.time()

    def _hilo():
        try:
            escanear_ahora()
        except Exception:
            pass
    threading.Thread(target=_hilo, daemon=True, name="zstats").start()
    return True


def _asegurar():
    """Lanza un recorrido si no hay datos o están viejos (y no se intentó hace poco)."""
    _cargar()
    d = _est["datos"]
    viejo = d is None or (time.time() - time.mktime(time.strptime(d["actualizado"], "%Y-%m-%dT%H:%M:%S"))) > _horas() * 3600
    if viejo and _auto() and not _est["en_curso"] and time.time() - _est["intento"] > ESPERA_REINTENTO:
        _est["intento"] = time.time()                       # aunque falle o no arranque, no se vuelve a intentar durante un rato
        _lanzar()


def refrescar(u):
    """Pedido explícito de recorrer de nuevo (personas de Ingeniería/Sistemas o el usuario de servicio de n8n)."""
    require(u, "zstats_refrescar")
    _cargar()
    return {"arrancó": _lanzar(), "en_curso": _est["en_curso"]}


def _base(u, familia=""):
    require(u, "zstats_ver")
    _asegurar()
    d = _est["datos"]
    meta = {"actualizando": _est["en_curso"], "progreso": f"{_est['progreso'][0]}/{_est['progreso'][1]}" if _est["en_curso"] else ""}
    if not d:
        meta.update({"disponible": False, "mensaje": "Todavía no hay un recorrido de las carpetas. Se está haciendo en segundo plano: tarda unos minutos; preguntá de nuevo en un rato."
                     if _est["en_curso"] or _auto() else "Todavía no hay un recorrido de las carpetas y el recorrido automático está apagado (Z_RESUMEN_AUTO=0): una persona tiene que pedirlo."})
        if _est["error"]:
            meta["error"] = _est["error"]
        return None, meta
    f = (familia or "").strip().lower()
    filas = [r for r in d["productos"] if not f or f in r["fam"].lower()]
    edad = (time.time() - time.mktime(time.strptime(d["actualizado"], "%Y-%m-%dT%H:%M:%S"))) / 3600
    meta.update({"disponible": True, "actualizado": d["actualizado"], "antiguedad_horas": round(edad, 1), "incompleto": bool(d.get("incompleto")),
                 "carpeta_revisada": d["raiz"], "filtro_familia": familia or ""})
    return filas, meta


def filas_con_lineas(u, familia=""):
    """(filas del último recorrido, datos de contexto) para exportar las filas amarillas y naranjas. Si el recorrido guardado es de antes de
    que se guardaran las filas (versión 1), no hay de dónde sacarlas: devuelve filas=None con el aviso."""
    filas, meta = _base(u, familia)
    if filas is None:
        return None, meta
    if (_est["datos"] or {}).get("version", 1) < 2:
        return None, meta | {"disponible": False, "mensaje": "El último recorrido es anterior a esta función y no guardó las filas amarillas y naranjas. "
                             "Pedí un recorrido nuevo (botón «Actualizar recorrido») y descargá de nuevo cuando termine: tarda unos minutos."}
    return filas, meta


MOTIVO = {"sin_lista": "Sin lista de materiales", "acceso_roto": "Acceso directo roto", "ilegible": "No se pudo leer",
          "solo_google_sheets": "Lista solo en Google Sheets", "sin_filas": "Lista sin filas"}


def lista_omitidos(filas):
    """[{categoria, familia, producto, motivo, ruta}]: todo lo que el recorrido NO leyó o salteó, con la ruta completa para revisarlo a mano.
    Dos clases: carpetas de producto sin lista leída (y por qué) y carpetas OBSOLETAS salteadas dentro de cada producto."""
    out = []
    for r in filas:
        if r["est"] != "leida":
            out.append({"categoria": MOTIVO.get(r["est"], r["est"]), "familia": r["fam"], "producto": r["prod"], "motivo": r.get("det", ""),
                        "ruta": r.get("ruta") or r.get("carp", "")})
        for o in r.get("obs", []):
            out.append({"categoria": "Carpeta obsoleta salteada", "familia": r["fam"], "producto": r["prod"],
                        "motivo": "Está dentro de una carpeta OBSOLETA/«codificacion OBSOLETA»: por regla no se leen sus listas", "ruta": o})
    return out


def omitidos(u, familia=""):
    """Lo omitido en el último recorrido, para mostrarlo en la pantalla y en el Excel."""
    filas, meta = _base(u, familia)
    if filas is None:
        return meta
    lst = lista_omitidos(filas)
    cuenta = Counter(x["categoria"] for x in lst)
    return meta | {"total": len(lst), "por_categoria": dict(cuenta), "items": lst,
                   "sin_ruta_completa": any(r["est"] != "leida" and not (r.get("carp") or r.get("ruta")) for r in filas)}


def familias():
    """Familias de las carpetas del último recorrido (más largas primero), para reconocer «la familia RC» en una pregunta."""
    _cargar()
    d = _est["datos"]
    return sorted({r["fam"] for r in d["productos"]}, key=lambda f: (-len(f), f)) if d else []


def _pct(a, b):
    return round(100 * a / b, 1) if b else None


def resumen(u, familia=""):
    filas, meta = _base(u, familia)
    if filas is None:
        return meta
    if not filas:
        return meta | {"productos": 0, "mensaje": f"No hay carpetas de la familia «{familia}»."}
    est = Counter(r["est"] for r in filas)
    leidas = [r for r in filas if r["est"] == "leida"]
    n_l, n_t = len(leidas), len(filas)
    con_n = sum(1 for r in leidas if r["n"] > 0)
    con_a = sum(1 for r in leidas if r["a"] > 0)
    solo_b = sum(1 for r in leidas if r["n"] == 0 and r["a"] == 0 and r["o"] == 0)
    con_o = sum(1 for r in leidas if r["o"] > 0)
    tot = sum(r["filas"] for r in leidas)
    suma = {k: sum(r[k] for r in leidas) for k in ("b", "a", "n", "o")}
    pase = Counter(r["pase"] for r in leidas)
    por = defaultdict(list)
    for r in filas:
        por[r["fam"]].append(r)
    fams = []
    for fam, lst in por.items():
        le = [r for r in lst if r["est"] == "leida"]
        cn = sum(1 for r in le if r["n"] > 0)
        fams.append({"familia": fam, "carpetas": len(lst), "con_lista_leida": len(le), "con_naranja": cn, "pct_con_naranja_sobre_con_lista": _pct(cn, len(le))})
    fams.sort(key=lambda x: (-x["con_naranja"], -x["carpetas"], x["familia"]))
    return meta | {
        "carpetas": n_t, "con_lista_leida": n_l,
        "estados": {"con_lista_leida": est["leida"], "sin_lista": est["sin_lista"], "acceso_roto": est["acceso_roto"], "solo_google_sheets": est["solo_google_sheets"],
                    "ilegible": est["ilegible"], "sin_filas": est["sin_filas"]},
        "con_naranja": {"cantidad": con_n, "pct_sobre_con_lista": _pct(con_n, n_l), "pct_sobre_total_carpetas": _pct(con_n, n_t)},
        "con_amarillo": {"cantidad": con_a, "pct_sobre_con_lista": _pct(con_a, n_l), "pct_sobre_total_carpetas": _pct(con_a, n_t)},
        "con_otro_color": {"cantidad": con_o, "pct_sobre_con_lista": _pct(con_o, n_l)},
        "solo_blanco": {"cantidad": solo_b, "pct_sobre_con_lista": _pct(solo_b, n_l)},
        "sin_lista_o_no_leida": {"cantidad": n_t - n_l, "pct_sobre_total_carpetas": _pct(n_t - n_l, n_t)},
        "filas": {"total": tot, "blanco": suma["b"], "amarillo": suma["a"], "naranja": suma["n"], "otro": suma["o"],
                  "pct_blanco": _pct(suma["b"], tot), "pct_amarillo": _pct(suma["a"], tot), "pct_naranja": _pct(suma["n"], tot)},
        "pase_a_azul_si_pidieran_hoy": {"pasa": pase["pasa"], "pasa_con_tarea": pase["pasa_con_tarea"], "bloquea": pase["bloquea"], "revisar": pase["revisar"]},
        "familias_con_mas_naranja": fams[:12],
        "base_de_los_porcentajes": "«sobre_con_lista» usa como base las carpetas cuya lista se pudo leer; «sobre_total_carpetas» usa todas las carpetas revisadas. "
                                   "Una carpeta cuenta como «con naranja» si tiene al menos una fila naranja en la última revisión de su lista."}


def _carpeta_de(r, rutas=None):
    """Ruta de la CARPETA del producto (para pegarla en el Explorador). «carp» es la carpeta; «ruta» es el archivo de la lista, salvo en
    recorridos guardados antes, donde «ruta» era la carpeta. `rutas` {(familia, producto): ruta} completa los recorridos más viejos."""
    c = r.get("carp")
    if not c:
        v = str(r.get("ruta") or "")
        c = "" if v.lower().endswith((".xlsx", ".xlsm", ".xls", ".ods", ".csv")) else v
    return c or (rutas or {}).get((r["fam"], r["prod"]), "")


def inconsistencias(u, tipo="", familia="", limite=None, rutas=None):
    """Hallazgos del último recorrido. Con `tipo` se devuelve UNA entrada por carpeta (con su ruta y todos sus detalles) y hasta 200; sin
    `tipo`, hasta 40 hallazgos sueltos. `rutas` {(familia, producto): ruta} completa las rutas de recorridos guardados antes de que se anotaran."""
    filas, meta = _base(u, familia)
    if filas is None:
        return meta
    hall = []
    por_clave = defaultdict(list)
    for r in filas:
        if r["clave"]:
            por_clave[r["clave"]].append(r)
    for r in filas:
        base = {"familia": r["fam"], "producto": r["prod"], "ruta": _carpeta_de(r, rutas)}
        if r["est"] == "sin_lista":
            hall.append(base | {"tipo": "sin_lista", "detalle": r["det"]})
        elif r["est"] == "acceso_roto":
            hall.append(base | {"tipo": "acceso_roto", "detalle": r["det"]})
        elif r["est"] in ("ilegible", "sin_filas"):
            hall.append(base | {"tipo": "ilegible", "detalle": r["det"]})
        elif r["est"] == "solo_google_sheets":
            hall.append(base | {"tipo": "solo_google", "detalle": r["det"]})
        if r["cod_fam"] and not r["cod_ok"]:
            hall.append(base | {"tipo": "codigo_invalido", "detalle": r["cod_err"] or "el código no cumple el instructivo"})
        elif not r["cod_fam"]:
            hall.append(base | {"tipo": "codigo_sin_regla", "detalle": f"ningún instructivo reconoce «{r['cod']}»"})
        for av in r["av"]:
            hall.append(base | {"tipo": "version", "detalle": av})
        if r["otras"] > 0:
            hall.append(base | {"tipo": "varias_listas", "detalle": f"{r['otras'] + 1} listas vigentes en la carpeta"})
    for lst in por_clave.values():
        if len(lst) > 1:
            hall.append({"familia": lst[0]["fam"], "producto": lst[0]["prod"], "ruta": _carpeta_de(lst[0], rutas), "tipo": "duplicado",
                         "detalle": "mismo código en: " + "; ".join(f"{x['fam']}/{x['prod']}" for x in lst[:4])})
    conteo = Counter(h["tipo"] for h in hall)
    if tipo in TIPOS_DE_FILAS:                               # las filas de color no se mezclan con las inconsistencias: solo si se piden
        letra, nombre = TIPOS_DE_FILAS[tipo]
        hall = []
        for r in filas:
            mias = [x for x in r.get("lin", []) if x[1] == letra]
            cant = r.get(letra, 0) or len(mias)
            if cant:
                det = [f"fila {x[0]}: {str(x[2] or 'sin código')[:30]} — {str(x[3])[:70]}" for x in mias[:6]]
                hall.append({"familia": r["fam"], "producto": r["prod"], "ruta": _carpeta_de(r, rutas), "tipo": tipo,
                             "detalle": f"{cant} fila(s) {nombre}(s) de {r['filas']}" + (" (se muestran hasta 6)" if cant > 6 else "") + (": " + "; ".join(det) if det else "")})
        conteo[tipo] = len(hall)
    if tipo:
        if tipo not in TIPOS:
            return meta | {"error": f"Tipo desconocido «{tipo}». Tipos válidos: {', '.join(TIPOS)}."}
        hall = [h for h in hall if h["tipo"] == tipo]
        por_carpeta = {}                                        # una entrada por carpeta, con todos sus detalles juntos
        for h in hall:
            e = por_carpeta.setdefault((h["familia"], h["producto"]), dict(h, detalle=[]))
            e["detalle"].append(h["detalle"])
        corte = 900 if tipo in TIPOS_DE_FILAS else 160
        hall = [dict(e, cantidad=len(e["detalle"]), detalle=" | ".join(d[:corte] for d in e["detalle"][:4])) for e in por_carpeta.values()]
    limite = max(1, min(int(limite or (200 if tipo else 40)), 200))
    return meta | {"carpetas_revisadas": len(filas), "cantidad_por_tipo": dict(conteo), "descripcion_de_tipos": TIPOS,
                   "total_filtrado": len(hall), "hallazgos": hall[:limite], "recortado": len(hall) > limite,
                   **({"nota": "total_filtrado son CARPETAS (una entrada por carpeta); cantidad_por_tipo cuenta hallazgos sueltos."} if tipo else {})}


def vacio_para_pruebas():
    """Deja el estado en memoria como recién arrancado (solo para pruebas)."""
    with _LOCK:
        _est.update({"datos": None, "cargado": False, "en_curso": False, "progreso": (0, 0), "intento": 0.0, "error": ""})
