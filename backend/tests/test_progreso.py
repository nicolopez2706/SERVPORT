"""Barra de progreso de tareas en curso: avance, porcentaje, tiempo restante, limpieza y conexión con el recorrido de Z:."""
import time
from pathlib import Path

import pytest

from test_core import env  # noqa: F401
from test_pase_azul import pz, _ldm, P, BLANCO, NARA  # noqa: F401
from test_core import env  # noqa: F401,F811
from app import progreso, zstats as Z
from app.config import settings
from app.router import dispatch
from app.security import make_token


def _enlace(destino, enlace):
    """Crea un enlace simbólico; en Windows sin «modo desarrollador» ni administrador no se puede (WinError 1314) y la prueba se saltea en vez de fallar."""
    import os
    try:
        os.symlink(destino, enlace)
    except OSError as e:
        pytest.skip(f"este equipo no permite crear enlaces simbólicos ({e.__class__.__name__})")


@pytest.fixture(autouse=True)
def limpio():
    progreso.vaciar_para_pruebas()
    yield
    progreso.vaciar_para_pruebas()


def test_avance_porcentaje_y_listo():
    progreso.iniciar("t", "Tarea", total=0, etapa="Buscando")
    t = progreso.listar()["tareas"][0]
    assert t["estado"] == "en_curso" and t["porcentaje"] is None and t["restante"] is None      # sin total: barra indeterminada
    progreso.avanzar("t", hecho=25, total=100, etapa="Leyendo")
    t = progreso.listar()["tareas"][0]
    assert t["porcentaje"] == 25.0 and t["etapa"] == "Leyendo" and progreso.listar()["en_curso"] == 1
    progreso.terminar("t", "ok")
    r = progreso.listar()
    t = r["tareas"][0]
    assert t["estado"] == "listo" and t["porcentaje"] == 100.0 and t["mensaje"] == "ok" and r["en_curso"] == 0


def test_tiempo_restante_aproximado(monkeypatch):
    progreso.iniciar("t", "Tarea", total=100)
    progreso._T["t"]["inicio"] -= 100                  # lleva 100 s
    progreso.avanzar("t", hecho=20)
    assert progreso.listar()["tareas"][0]["restante"] == 400          # 20 en 100 s -> faltan 80 -> 400 s


def test_se_limpian_las_terminadas_y_no_se_pisan_con_avances_tardios():
    progreso.iniciar("t", "Tarea", total=10)
    progreso.fallar("t", "se rompió")
    progreso.avanzar("t", hecho=5)                      # una tarea que falló ya no avanza
    t = progreso.listar()["tareas"][0]
    assert t["estado"] == "error" and t["hecho"] == 0 and "rompió" in t["mensaje"]
    progreso._T["t"]["fin"] -= progreso.CONSERVAR_ERROR + 1
    assert progreso.listar()["tareas"] == []


def test_context_manager_marca_error_y_relanza():
    with progreso.tarea("a", "A", total=2) as t:
        t.avanzar(hecho=1)
    assert progreso.listar()["tareas"][0]["estado"] == "listo"
    with pytest.raises(ValueError):
        with progreso.tarea("b", "B"):
            raise ValueError("x")
    est = {x["id"]: x["estado"] for x in progreso.listar()["tareas"]}
    assert est == {"a": "listo", "b": "error"}


def test_el_recorrido_de_z_informa_su_avance(pz, monkeypatch):
    monkeypatch.setenv("Z_RESUMEN_AUTO", "0")
    Z.vacio_para_pruebas()
    Z.escanear_ahora()
    t = {x["id"]: x for x in progreso.listar()["tareas"]}["zstats"]
    assert t["estado"] == "listo" and t["total"] == 4 and t["hecho"] == 4 and t["vista"] == "listas-colores"
    assert "carpetas con lista leída" in t["mensaje"]


def test_el_recorrido_de_z_que_falla_queda_como_error(pz, monkeypatch):
    Z.vacio_para_pruebas()
    monkeypatch.setattr(Z.ldm, "_productos", lambda *a, **k: (_ for _ in ()).throw(OSError("Z: no responde")))
    with pytest.raises(OSError):
        Z.escanear_ahora()
    t = {x["id"]: x for x in progreso.listar()["tareas"]}["zstats"]
    assert t["estado"] == "error" and "no responde" in t["mensaje"]


def test_ruta_requiere_sesion(pz):
    u, *_ = pz
    st, _ = dispatch("GET", "/api/progreso", {}, {}, None)
    assert st == 401
    progreso.iniciar("t", "Tarea", total=4)
    st, r = dispatch("GET", "/api/progreso", {}, {}, make_token("ing@x"))
    assert st == 200 and r["en_curso"] == 1 and r["tareas"][0]["titulo"] == "Tarea"


def test_recorrido_en_paralelo_da_lo_mismo_que_de_a_uno(pz, monkeypatch):
    """Z_HILOS cambia la velocidad, no el resultado: mismas carpetas, mismo orden, mismos números."""
    from app import ldm
    from app.config import settings
    docs = settings.docs_root

    def correr(hilos):
        monkeypatch.setenv("Z_HILOS", str(hilos))
        prods, marca = ldm._productos(docs, "")
        Z.vacio_para_pruebas()
        d = Z.escanear_ahora()
        return [(f, n) for f, n, _ in prods], marca, [(r["fam"], r["prod"], r["est"], r["n"], r["a"], r["filas"]) for r in d["productos"]]
    uno, ocho = correr(1), correr(8)
    assert uno == ocho and len(uno[0]) == 4 and uno[1] is True
    assert ldm._hilos() == 8
    monkeypatch.setenv("Z_HILOS", "x")
    assert ldm._hilos() == 8
    monkeypatch.setenv("Z_HILOS", "0")
    assert ldm._hilos() == 1


def test_segundo_recorrido_reusa_las_listas_que_no_cambiaron(pz, monkeypatch):
    """El segundo recorrido no vuelve a abrir las listas sin cambios; si una cambia (fecha/tamaño), esa sí se lee de nuevo."""
    import os
    from app import bom_colores, ldm
    from app.config import settings
    monkeypatch.delenv("Z_CACHE", raising=False)
    ldm._C.update(ruta=None, listas={}, sucio=False)
    llamadas = []
    orig = bom_colores.analizar
    monkeypatch.setattr(bom_colores, "analizar", lambda p: (llamadas.append(str(p)), orig(p))[1])
    Z.vacio_para_pruebas()
    d1 = Z.escanear_ahora()
    n1 = len(llamadas)
    assert n1 >= 3 and (settings.data_dir / "z_cache_listas.json").exists()
    llamadas.clear()
    d2 = Z.escanear_ahora()
    assert llamadas == []                                           # nada se volvió a abrir
    quitar = lambda d: [{k: v for k, v in r.items()} for r in d["productos"]]
    assert quitar(d1) == quitar(d2)                                 # y el resultado es idéntico
    assert "sin cambios reusadas" in {x["id"]: x for x in progreso.listar()["tareas"]}["zstats"]["mensaje"]
    # un archivo que cambia se vuelve a leer
    for r in d1["productos"]:
        if r["est"] == "leida":
            carpeta = next(c for f, n, c in ldm._productos(settings.docs_root)[0] if n == r["prod"])
            arch = next(p for p, _ in ldm._recorrer(carpeta) if p.name == r["arch"] or p.suffix.lower() in (".xlsx", ".ods", ".xls"))
            os.utime(arch, ns=(arch.stat().st_atime_ns, arch.stat().st_mtime_ns + 5_000_000_000))
            break
    llamadas.clear()
    Z.escanear_ahora()
    assert len(llamadas) == 1
    # Z_CACHE=0 la apaga
    monkeypatch.setenv("Z_CACHE", "0")
    llamadas.clear()
    Z.escanear_ahora()
    assert len(llamadas) == n1


def test_cancelar_pide_permiso_y_marca_la_tarea(pz):
    from app.permissions import PermissionDenied
    u, *_ = pz
    progreso.iniciar("z", "Z", total=10, cancelable=True, permiso="zstats_refrescar")
    progreso.iniciar("fija", "Fija", total=10)                                    # sin cancelable
    t = {x["id"]: x for x in progreso.listar()["tareas"]}
    assert t["z"]["cancelable"] and t["z"]["permiso"] == "zstats_refrescar" and not t["fija"]["cancelable"]
    with pytest.raises(ValueError):
        progreso.pedir_cancelar(u["ing@x"], "fija")
    with pytest.raises(LookupError):
        progreso.pedir_cancelar(u["ing@x"], "no-existe")
    with pytest.raises(PermissionDenied):
        progreso.pedir_cancelar({"role": "Colaborador", "email": "c@x", "name": "C"}, "z")
    assert not progreso.cancelada("z")
    progreso.pedir_cancelar({**u["ing@x"], "name": "Ana"}, "z")
    assert progreso.cancelada("z")
    assert {x["id"]: x for x in progreso.listar()["tareas"]}["z"]["cancelando"] is True
    progreso.marcar_cancelado("z")
    t = {x["id"]: x for x in progreso.listar()["tareas"]}["z"]
    assert t["estado"] == "cancelado" and "Ana" in t["mensaje"] and not t["cancelable"] and not progreso.cancelada("z")


def test_context_manager_con_cancelada_no_es_error():
    with progreso.tarea("c", "C", cancelable=True):
        raise progreso.Cancelada()
    assert progreso.listar()["tareas"][0]["estado"] == "cancelado"


def test_cancelar_el_recorrido_conserva_el_resultado_anterior(pz, monkeypatch):
    monkeypatch.setenv("Z_RESUMEN_AUTO", "0")
    monkeypatch.setenv("Z_HILOS", "1")
    Z.vacio_para_pruebas()
    bueno = Z.escanear_ahora()
    from app import ldm
    n = {"c": 0}
    orig = ldm.escanear_producto

    def cancelando(*a, **k):
        n["c"] += 1
        if n["c"] == 2:
            progreso._T["zstats"]["cancelar"], progreso._T["zstats"]["quien"] = True, "Nico"
        if n["c"] >= 2:
            time.sleep(1.2)                                    # da tiempo a que el bucle principal vea el pedido de cancelar
        return orig(*a, **k)
    monkeypatch.setattr(ldm, "escanear_producto", cancelando)
    r = Z.escanear_ahora()
    t = {x["id"]: x for x in progreso.listar()["tareas"]}["zstats"]
    assert t["estado"] == "cancelado" and "Nico" in t["mensaje"]
    assert r == bueno and Z._est["datos"] == bueno and Z._est["en_curso"] is False       # no se pisó el último recorrido bueno


def test_ruta_cancelar(pz):
    u, *_ = pz
    progreso.iniciar("z", "Z", total=10, cancelable=True, permiso="zstats_refrescar")
    st, r = dispatch("POST", "/api/progreso/cancelar", {}, {"id": "z"}, make_token("ing@x"))
    assert st == 200 and progreso.cancelada("z")
    st, r = dispatch("POST", "/api/progreso/cancelar", {}, {"id": "z"}, None)
    assert st == 401
    st, r = dispatch("POST", "/api/progreso/cancelar", {}, {"id": "nada"}, make_token("ing@x"))
    assert st == 404


def test_una_carpeta_colgada_no_frena_el_recorrido(pz, monkeypatch):
    import threading
    import time as _t
    monkeypatch.setenv("Z_TIMEOUT_ITEM", "5")
    monkeypatch.setattr(Z, "_timeout_item", lambda: 0.6)
    liberar = threading.Event()
    orig = Z._registro

    def lento(fam, nom, carpeta):
        if nom == colgada[0]:
            liberar.wait(10)                                   # simula una lectura de Z: que no vuelve
        return orig(fam, nom, carpeta)
    from app import ldm
    prods, _ = ldm._productos(settings.docs_root, "")
    assert len(prods) >= 3
    colgada = [prods[1][1]]
    monkeypatch.setattr(Z, "_registro", lento)
    avances = []
    t0 = _t.time()
    res, cortado = Z._leer_todo(prods, 2, lambda h, u: avances.append(h), lambda: False, (_t.time(), 60))
    liberar.set()
    assert cortado == "" and _t.time() - t0 < 8
    assert all(r is not None for r in res) and len(res) == len(prods)
    assert res[1]["est"] == "ilegible" and "tiempo agotado" in res[1]["det"]
    assert avances[-1] == len(prods) and avances == sorted(avances)
    assert [r["prod"] for r in res] == [p[1] for p in prods]   # mismo orden que la entrada


def test_la_busqueda_en_frio_muestra_la_tarjeta_del_indice_con_avance(env, monkeypatch):
    """«Cambiar un código» (preview) arma el índice si venció: eso queda a la vista en la barra, con las planillas leídas y el total."""
    from app import engine
    vistos = []
    real = progreso.avanzar

    def espia(id, hecho=None, total=None, etapa=None):
        vistos.append((id, hecho, total, etapa))
        return real(id, hecho, total, etapa)
    monkeypatch.setattr(progreso, "avanzar", espia)
    services, u, docs, data = env
    engine.invalidate() if hasattr(engine, "invalidate") else None
    r = engine.scan(docs, 0)[0]
    assert r
    assert any(v[0] == "indice" and v[2] and v[2] >= len(r) for v in vistos)                  # informó «n de total» planillas
    assert not progreso.listar()["tareas"]                       # fue instantáneo: no queda una tarjeta «Listo» molestando


def test_si_ya_hay_tarjeta_del_indice_la_busqueda_no_la_pisa(env):
    from app import engine
    services, u, docs, data = env
    progreso.iniciar("indice", "Preparando el índice de planillas", etapa="Arranque")
    engine.scan(docs, 0)
    t = progreso.listar()["tareas"][0]
    assert t["estado"] == "en_curso" and t["titulo"] == "Preparando el índice de planillas"     # la cierra quien la abrió (el arranque)


def test_un_indice_lento_deja_su_tarjeta_en_listo(env, monkeypatch):
    from app import engine
    services, u, docs, data = env
    reloj = iter([0.0, 10.0, 10.0, 10.0, 10.0, 10.0])
    real = engine.time.monotonic
    monkeypatch.setattr(engine.time, "monotonic", lambda: next(reloj, real()))
    engine._scan_con_barra(docs, "Armando el índice")
    t = progreso.listar()["tareas"][0]
    assert t["estado"] == "listo" and "planillas" in t["mensaje"]


def test_accesos_directos_en_paralelo_dan_lo_mismo_que_de_a_uno(env, monkeypatch):
    """Más de 40 accesos: se resuelven en varios hilos, pero el resultado y el orden tienen que ser idénticos al de a uno."""
    import os
    from app import engine
    services, u, docs, data = env
    dest = docs / "MODULOS/MDA100/MDA100_L1V1R0_14-07-22.xlsx"
    carp = docs / "ACCESOS"
    carp.mkdir()
    for i in range(45):
        _enlace(dest if i % 3 else docs / "no_existe.xlsx", carp / f"acc{i:02d}.xlsx")
    visto = []
    real = progreso.avanzar
    monkeypatch.setattr(progreso, "avanzar", lambda id, hecho=None, total=None, etapa=None: (visto.append(etapa), real(id, hecho, total, etapa))[1])
    progreso.iniciar("indice", "t")

    def corrida(hilos):
        monkeypatch.setenv("LINKS_HILOS", str(hilos))
        engine.invalidate_scan()
        return [(l["lnk"].name, l["status"], str(l["target"])) for l in engine.discover(docs)["links"]]
    en_paralelo, de_a_uno = corrida(8), corrida(1)
    assert len(en_paralelo) == 45 and en_paralelo == de_a_uno
    assert any(e and "accesos directos" in e for e in visto)                         # informó el avance de esa etapa


def test_el_recorrido_en_varios_hilos_da_exactamente_lo_mismo_que_de_a_una_carpeta(env, monkeypatch):
    import os
    from app import engine
    services, u, docs, data = env
    for i in range(30):                                  # árbol con varios niveles, accesos y marcas de bloqueo
        d = docs / f"FAM{i % 4}" / f"sub{i}" / "interna"
        d.mkdir(parents=True)
        for nombre in (f"P{i}_L1V1R0_01-01-25.xlsx", f"~$P{i}.xlsx", "nota.txt"):
            (d / nombre).write_bytes(b"x")
        _enlace(docs / "MODULOS", d / "acceso")

    def corrida(hilos):
        monkeypatch.setenv("WALK_HILOS", str(hilos))
        idx, lnks = engine._walk(docs)
        return ([str(p) for p in idx.files.values()], [(str(p), k) for p, k in lnks], sorted(idx.dirs), sorted(idx.locks), dict(idx.sigs))
    assert corrida(8) == corrida(1)
    assert len(corrida(8)[0]) >= 30


def test_mientras_se_actualiza_en_segundo_plano_las_busquedas_usan_el_ultimo_recorrido(env, monkeypatch):
    from app import engine
    services, u, docs, data = env
    engine.scan(docs, 30)                                # deja un recorrido guardado
    clave = str(docs)
    t, d1, d2, d3 = engine._SNAP[clave]
    engine._SNAP[clave] = (t - 1000, d1, d2, d3)         # ya venció
    llamadas = []
    monkeypatch.setattr(engine, "scan_full", lambda root: (llamadas.append(1), (d1, d2, d3))[1])
    engine._REFRESCANDO[0] = True
    try:
        assert engine.scan(docs, 30)[0] is d1 and not llamadas     # no espera ni recorre: usa el anterior
    finally:
        engine._REFRESCANDO[0] = False
    engine.scan(docs, 30)
    assert llamadas                                      # sin actualización en marcha, un recorrido vencido sí se rehace


def test_revisiones_y_obsoletos_no_recorre_z_dos_veces_y_da_lo_mismo_que_antes(env, monkeypatch):
    """La pantalla pedía dos recorridos completos de Z:; ahora usa uno solo (el reciente) y la lista de pendientes sale idéntica."""
    from app import engine
    services, u, docs, data = env
    d = docs / "MODULOS/MDA100"
    for n in ("MDA100_L1V1R1_20-07-22.xlsx", "MDA100_L1V1R2_21-07-22.xlsx"):          # dos revisiones de la misma versión: la vieja va a OBSOLETO
        (d / n).write_bytes((d / "MDA100_L1V1R0_14-07-22.xlsx").read_bytes())
    de_a_una = engine.cleanup_folders(docs, dry_run=True)
    reciente = engine.cleanup_pendientes(docs, 60)
    assert de_a_una and sorted(map(str, de_a_una), key=str) == sorted(map(str, reciente), key=str)
    llamadas = []
    real = engine.scan_full
    monkeypatch.setattr(engine, "scan_full", lambda root: (llamadas.append(1), real(root))[1])
    monkeypatch.setenv("SCAN_TTL", "30")
    engine.invalidate_scan()
    st = services.revision_status(u["ing@x"])
    assert len(llamadas) == 0 and st["por_limpiar"]       # el análisis nuevo no recorre Z: dos veces ni una: usa el que tiene guardado


def test_una_tarea_con_etapas_muestra_un_solo_porcentaje_que_nunca_baja():
    """El índice pasa por carpetas, accesos directos y lectura de planillas: cada etapa ocupa un tramo del 0 al 100 % y la barra no vuelve a cero al cambiar de etapa."""
    progreso.vaciar_para_pruebas()
    progreso.iniciar("indice", "Armando el índice")
    progreso.fase("indice", 0, 35)
    assert progreso.listar()["tareas"][0]["porcentaje"] is None                    # carpetas sin total conocido: no inventa un %
    progreso.avanzar("indice", 50, 100)
    assert progreso.listar()["tareas"][0]["porcentaje"] == 17.5                    # mitad de las carpetas = mitad del primer tramo
    progreso.fase("indice", 35, 50)
    progreso.avanzar("indice", 0, 40)
    assert progreso.listar()["tareas"][0]["porcentaje"] == 35.0                    # arranca la etapa siguiente donde terminó la anterior
    progreso.fase("indice", 50, 100)
    progreso.avanzar("indice", 10, 20)
    t = progreso.listar()["tareas"][0]
    assert t["porcentaje"] == 75.0 and t["hecho"] == 10 and t["total"] == 20      # «hecho de total» sigue siendo el de la etapa actual
    progreso.avanzar("indice", 0, 0)
    assert progreso.listar()["tareas"][0]["porcentaje"] == 50.0                    # etapa sin total todavía: se queda en el inicio del tramo, no vuelve a 0
    progreso.terminar("indice", "listo")
    assert progreso.listar()["tareas"][0]["porcentaje"] == 100.0
