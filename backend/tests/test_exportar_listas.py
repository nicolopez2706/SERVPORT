"""Exportar a Excel las filas naranja (Ingeniería) y amarillas (Abastecimiento) de las listas de materiales. Datos inventados."""
import base64
import io
import json

import openpyxl
import pytest

from test_core import env  # noqa: F401
from test_pase_azul import pz, P, AMAR, NARA  # noqa: F401
from app import bom_colores
from app import exportar_listas as EX
from app import zstats as Z
from app.permissions import PermissionDenied
from app.router import dispatch
from app.security import make_token


@pytest.fixture()
def zs(pz, monkeypatch):
    Z.vacio_para_pruebas()
    monkeypatch.setenv("Z_RESUMEN_AUTO", "0")
    monkeypatch.setenv("EXPORTAR_LISTAS", "1")                                  # en esta PC está prendida
    u, docs, arch, filas = pz
    Z.escanear_ahora()
    return u, docs


def _libro(r):
    return openpyxl.load_workbook(io.BytesIO(base64.b64decode(r["base64"])))


def _filas(ws):
    return [list(f) for f in ws.iter_rows(min_row=2, values_only=True)]


def test_las_filas_coloreadas_se_guardan_con_su_codigo_y_detalle():
    fila = lambda *c: [(t, col) for t, col in c]
    filas = [
        fila(("Item", None), ("Referencia", None), ("Detalle", None), ("Código Magnus", None), ("Cantidad", None)),
        fila(("1", None), ("R1", None), ("Tornillo", None), ("TOR001", None), ("4", None)),
        fila(("2", "#FFFF00"), ("R2", "#FFFF00"), ("Cable", "#FFFF00"), ("CAB002", "#FFFF00"), ("2", "#FFFF00")),
        fila(("3", "#FFC000"), ("R3", None), ("Placa a definir", "#FFC000"), ("", "#FFC000"), ("1", None)),
    ]
    r = bom_colores.clasificar_filas(filas)
    assert (r["blanco"], r["amarillo"], r["naranja"]) == (1, 1, 1)
    assert r["lineas"] == [
        {"fila": 3, "color": "amarillo", "codigo": "CAB002", "detalle": "Cable", "cantidad": "2", "texto": ""},
        {"fila": 4, "color": "naranja", "codigo": "", "detalle": "Placa a definir", "cantidad": "1", "texto": ""},
    ]


def test_sin_encabezado_se_guarda_el_principio_de_la_fila():
    filas = [[("a", None), ("b", "#FFFF00"), ("c", None)]]
    r = bom_colores.clasificar_filas(filas)
    assert r["lineas"][0]["fila"] == 1 and r["lineas"][0]["texto"] == "a | b | c" and r["lineas"][0]["codigo"] == ""


def test_el_recorrido_guarda_las_filas_y_el_excel_las_separa_por_color(zs):
    u, _ = zs
    d = json.loads(Z._ruta().read_text(encoding="utf-8"))
    assert d["version"] == 2
    r = EX.exportar(u["ing@x"])
    wb = _libro(r)
    assert wb.sheetnames == ["Naranjas - Ingeniería", "Amarillos - Abastecimiento", "Productos", "Omitidos", "Info"]
    nara = _filas(wb["Naranjas - Ingeniería"])
    amar = _filas(wb["Amarillos - Abastecimiento"])
    # TMS0K3009AA tiene la fila 3 en naranja (la 4 en amarillo); BBXYZ100_55_AA, la fila 3 en amarillo
    assert [(f[0], f[1], f[2], f[3], f[4]) for f in nara] == [("TR", "TMS0K3009AA", 3, "COD0002", "Insumo 2")]
    assert [(f[0], f[1], f[2], f[3]) for f in amar] == [("BB", "BBXYZ100_55_AA", 3, "COD0002"), ("TR", "TMS0K3009AA", 4, "COD0003")]
    assert nara[0][6].startswith("TMS0K3009AA_L1V1R0")
    assert r["resumen"]["filas"] == {"naranja": 1, "amarillo": 2} and r["resumen"]["sin_lista"] == 1
    prod = {f[1]: f[2:5] for f in _filas(wb["Productos"])}
    assert prod == {"BBXYZ100_55_AA": [0, 1, 2], "TMS0K3009AA": [1, 1, 3]}                      # el producto todo blanco no aparece
    info = dict(_filas(wb["Info"]))
    assert info["Carpetas revisadas"] == 4 and info["Con lista leída"] == 3 and info["Recorrido incompleto"] == "no"


def test_un_solo_color_para_cada_area(zs):
    u, _ = zs
    r = EX.exportar(u["ing@x"], "naranja")
    wb = _libro(r)
    assert wb.sheetnames == ["Naranjas - Ingeniería", "Productos", "Omitidos", "Info"] and r["name"].startswith("listas_naranjas_ingenieria_")
    assert [f[1] for f in _filas(wb["Productos"])] == ["TMS0K3009AA"]
    r = EX.exportar(u["ab@x"], "amarillo")
    wb = _libro(r)
    assert wb.sheetnames == ["Amarillos - Abastecimiento", "Productos", "Omitidos", "Info"] and r["resumen"]["filas"] == {"amarillo": 2}
    assert r["name"].startswith("listas_amarillos_abastecimiento_")


def test_filtro_por_familia_y_errores_claros(zs):
    u, _ = zs
    r = EX.exportar(u["ing@x"], "todos", "bb")
    assert r["resumen"]["filas"] == {"naranja": 0, "amarillo": 1} and r["name"].endswith(".xlsx") and "_bb_" in r["name"]
    with pytest.raises(ValueError, match="Color desconocido"):
        EX.exportar(u["ing@x"], "rojo")
    with pytest.raises(ValueError, match="No hay carpetas de la familia"):
        EX.exportar(u["ing@x"], "todos", "NOEXISTE")


def test_sin_recorrido_o_con_recorrido_viejo_avisa_que_hay_que_actualizar(pz, monkeypatch):
    monkeypatch.setenv("EXPORTAR_LISTAS", "1")
    u, *_ = pz
    Z.vacio_para_pruebas()
    monkeypatch.setenv("Z_RESUMEN_AUTO", "0")
    with pytest.raises(ValueError, match="Todavía no hay un recorrido"):
        EX.exportar(u["ing@x"])
    Z.escanear_ahora()
    d = json.loads(Z._ruta().read_text(encoding="utf-8"))
    d["version"] = 1                                                           # recorrido hecho antes de guardar las filas
    for p in d["productos"]:
        p.pop("lin", None)
    Z._ruta().write_text(json.dumps(d), encoding="utf-8")
    Z.vacio_para_pruebas()
    with pytest.raises(ValueError, match="Actualizar recorrido"):
        EX.exportar(u["ing@x"])


def test_permisos_y_ruta(zs):
    u, _ = zs
    with pytest.raises(PermissionDenied):
        EX.exportar({"role": "Administración", "email": "a@x", "name": "x"})
    st, r = dispatch("GET", "/api/zstats/exportar", {"color": "amarillo"}, {}, make_token("ing@x"))
    assert st == 200 and r["name"].endswith(".xlsx") and base64.b64decode(r["base64"])[:2] == b"PK"
    st, r = dispatch("GET", "/api/zstats/exportar", {"color": "rojo"}, {}, make_token("ing@x"))
    assert st == 400 and "Color desconocido" in r["detail"]
    st, _ = dispatch("GET", "/api/zstats/exportar", {}, {}, None)
    assert st == 401


def test_apagada_por_defecto_no_se_ofrece_ni_se_puede_usar(zs, monkeypatch):
    u, _ = zs
    monkeypatch.delenv("EXPORTAR_LISTAS", raising=False)
    st, me = dispatch("GET", "/api/me", {}, {}, make_token("ing@x"))
    assert st == 200 and "zstats_exportar" not in me["perms"] and "zstats_ver" in me["perms"]      # el resto sigue igual
    st, r = dispatch("GET", "/api/zstats/exportar", {}, {}, make_token("ing@x"))
    assert st == 403 and "EXPORTAR_LISTAS=1" in r["detail"]
    monkeypatch.setenv("EXPORTAR_LISTAS", "1")
    st, me = dispatch("GET", "/api/me", {}, {}, make_token("ing@x"))
    assert "zstats_exportar" in me["perms"]


def test_el_excel_trae_las_rutas_completas_de_la_carpeta_y_del_archivo(zs):
    """Para pegar la ruta en el Explorador y abrir rápido: carpeta del producto y archivo, completas y que existan."""
    from pathlib import Path
    u, docs = zs
    wb = _libro(EX.exportar(u["ing@x"], "todos"))
    for hoja in ("Naranjas - Ingeniería", "Amarillos - Abastecimiento", "Productos"):
        ws = wb[hoja]
        enc = [c.value for c in ws[1]]
        ic, ia = enc.index("Carpeta del producto (ruta completa)"), enc.index("Archivo (ruta completa)")
        filas = _filas(ws)
        assert filas
        for f in filas:
            assert f[ic] and Path(f[ic]).is_dir() and Path(f[ic]).is_absolute()
            assert f[ia] and Path(f[ia]).is_file() and Path(f[ia]).name == f[enc.index("Archivo")]
            assert Path(f[ia]).parent == Path(f[ic]) or str(docs) in f[ia]
    info = dict(_filas(wb["Info"]))
    assert "Explorador" in info["Cómo abrir rápido"]


def test_un_recorrido_viejo_sin_rutas_avisa_en_vez_de_dejar_celdas_vacias(zs):
    u, _ = zs
    for r in Z._est["datos"]["productos"]:
        r.pop("carp", None); r.pop("ruta", None)
    info = dict(_filas(_libro(EX.exportar(u["ing@x"], "todos"))["Info"]))
    assert "sin ruta completa" in info["Avisos"]


def test_el_excel_y_la_pantalla_listan_lo_omitido_con_motivo_y_ruta(zs):
    """Todo lo que no se leyó o se salteó figura con su ruta completa (hoja «Omitidos» y GET /api/zstats/omitidos) para revisarlo a mano."""
    from pathlib import Path
    u, docs = zs
    wb = _libro(EX.exportar(u["ing@x"], "todos"))
    filas = _filas(wb["Omitidos"])
    assert [c.value for c in wb["Omitidos"][1]] == ["Qué se omitió", "Familia", "Producto", "Motivo", "Ruta completa (para revisar a mano)"]
    sin = [f for f in filas if f[0] == "Lista solo en Google Sheets"]
    assert len(sin) == 1 and sin[0][3] and Path(sin[0][4]).is_dir()                   # 1 carpeta con la lista solo en Google en el escenario de prueba
    info = dict(_filas(wb["Info"]))
    assert str(len(filas)) in info["Omitidos (hoja «Omitidos»)"]
    api = Z.omitidos(u["ing@x"])
    assert api["total"] == len(filas) and api["por_categoria"]["Lista solo en Google Sheets"] == 1
    assert all(x["ruta"] for x in api["items"])


def test_las_carpetas_obsoletas_salteadas_se_anotan_con_su_ruta(zs):
    from pathlib import Path
    from app import ldm
    u, docs = zs
    prod = next(p for p in docs.rglob("*") if p.is_dir() and p.name == "TMS0K3009AA")
    (prod / "OBSOLETO").mkdir(exist_ok=True)
    (prod / "TMS0K3009AA - codificacion OBSOLETA").mkdir(exist_ok=True)
    fila = ldm.escanear_producto("TR", prod.name, prod)
    assert sorted(Path(x).name for x in fila["obsoletas"]) == ["OBSOLETO", "TMS0K3009AA - codificacion OBSOLETA"]
