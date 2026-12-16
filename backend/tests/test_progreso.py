"""Barra de progreso de tareas en curso: avance, porcentaje, tiempo restante, limpieza y conexión con el recorrido de Z:."""
import time

import pytest

from test_core import env  # noqa: F401
from test_pase_azul import pz, _ldm, P, BLANCO, NARA  # noqa: F401
from app import progreso, zstats as Z
from app.router import dispatch
from app.security import make_token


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
