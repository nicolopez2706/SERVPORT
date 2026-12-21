"""Toda la unidad de Google Drive en los demás módulos, con un Google de mentira que guarda estado:
  * listas de materiales (colores, pase a azul, Lexa): listas de Drive sin acceso directo en Z: y productos que solo están en Drive;
  * revisiones y obsoletos: las mismas reglas que en Z: (revisión anterior, copias, más de 10 años), ejecutar solo con GOOGLE_ESCRIBIR=1, deshacer;
  * ritmo de las consultas a Google Sheets (límite por minuto de Google)."""
import json
import re
import sys
import urllib.parse
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import google_drive as G  # noqa: E402
from test_google_pedidos import Drive as DriveBase  # noqa: E402

VIEJO = "2010-03-01T10:00:00.000Z"
LISTA = {(1, 1): "Código", (1, 2): "Descripción", (1, 3): "Cantidad", (2, 1): "DIS206AA", (2, 2): "Disipador", (2, 3): 4,
         (3, 1): "OTRO01", (3, 2): "Otro", (3, 3): 1}


def _hoja(nombre, padre, mod, celdas=None):
    return {"name": nombre, "mime": G.MIME_HOJA, "parents": [padre], "trashed": False, "mod": mod,
            "hojas": [{"id": 0, "titulo": "Items", "celdas": dict(celdas or LISTA)}]}


def _carpeta(nombre, padre):
    return {"name": nombre, "mime": G.MIME_CARPETA, "parents": [padre], "trashed": False}


class Drive(DriveBase):
    """La unidad «Doc_Productos»:
    04 - SISTEMAS_CC/
        RIT4H2MA 110/            RIT4H2MA_L2V2R0, RIT4H2MA_L2V2R1          (producto que solo está en Drive; R0 va a OBSOLETO)
        MDA100/                  LDM-MDA100_L1V1R0, Copia de LDM-MDA100_L1V1R0 (igual, más vieja: va a OBSOLETO)
            OBSOLETO/            MDA100_L1V0R0 (de 2010: más de 10 años)"""

    def __init__(self):
        super().__init__()
        self.archivos = {
            "F1": _carpeta("04 - SISTEMAS_CC", "U1"),
            "P1": _carpeta("RIT4H2MA 110", "F1"),
            "S0": _hoja("RIT4H2MA_L2V2R0", "P1", "2026-11-01T10:00:00.000Z"),
            "S1": _hoja("RIT4H2MA_L2V2R1", "P1", "2026-12-01T10:00:00.000Z"),
            "P2": _carpeta("MDA100", "F1"),
            "S2": _hoja("LDM-MDA100_L1V1R0", "P2", "2026-12-10T10:00:00.000Z"),
            "S3": _hoja("Copia de LDM-MDA100_L1V1R0", "P2", "2026-12-05T10:00:00.000Z"),
            "FO": _carpeta("OBSOLETO", "P2"),
            "S4": _hoja("MDA100_L1V0R0", "FO", VIEJO),
        }
        self.movidas = []

    def __call__(self, metodo, url, cuerpo=None, cab=None):
        u = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(u.query)
        m = re.fullmatch(r"/drive/v3/files/([^/]+)", u.path)
        if m and metodo == "PATCH" and "addParents" in q:
            a = self.archivos[m.group(1)]
            assert q["removeParents"][0] in a["parents"]
            a["parents"] = [q["addParents"][0]]
            body = json.loads(cuerpo) if cuerpo else {}
            if body.get("name"):
                a["name"] = body["name"]
            self.movidas.append((m.group(1), q["removeParents"][0], q["addParents"][0]))
            return 200, b'{"id": "x"}'
        if u.path == "/drive/v3/files" and metodo == "GET" and "name =" not in q.get("q", [""])[0] and "in parents" in q.get("q", [""])[0]:
            padre = re.search(r"'([^']+)' in parents", q["q"][0]).group(1)
            return 200, json.dumps({"files": [{"id": i} for i, a in self.archivos.items() if padre in a["parents"] and not a["trashed"]]}).encode()
        return super().__call__(metodo, url, cuerpo, cab)

    def carpeta_de(self, fid):
        return self.archivos[fid]["parents"][0]


@pytest.fixture()
def drv(tmp_path, monkeypatch):
    docs, data = tmp_path / "docs", tmp_path / "data"
    monkeypatch.setenv("DOCS_ROOT", str(docs))
    monkeypatch.setenv("DATA_DIR", str(data))
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    f = tmp_path / "cuenta.json"
    f.write_text(json.dumps({"type": "service_account", "client_email": "robot@p.iam.gserviceaccount.com", "private_key": pem}))
    monkeypatch.setenv("GOOGLE_CREDENCIALES", str(f))
    monkeypatch.setenv("GOOGLE_DRIVE_COMPLETO", "1")
    G._tok.update(valor="", vence=0)
    G._arbol.update(momento=0.0, datos=None)
    d = Drive()
    monkeypatch.setattr(G, "_pedir_http", d)
    from app import engine, ldm, limpieza
    engine.reset_cache()
    limpieza.invalidar()
    ldm._DP.update(ar=None, datos=None, fallo=0.0)
    ldm._C.update(ruta=None, listas={}, sucio=False)
    (docs / "SISTEMAS_CC" / "Productos_Catalogo" / "MDA100").mkdir(parents=True)      # el producto existe en Z:, pero su lista está en Drive
    yield d, docs
    engine.reset_cache()
    limpieza.invalidar()


# ------------------------------------------------------------------ listas de materiales
def test_lista_en_drive_sin_acceso_directo_y_producto_solo_en_drive(drv):
    d, docs = drv
    from app import ldm
    prods, _ = ldm._productos(docs)
    por_nombre = {nom: (fam, carpeta) for fam, nom, carpeta in prods}
    assert set(por_nombre) == {"MDA100", "RIT4H2MA 110"}                      # MDA100 de Z: y el producto que solo está en Drive
    fam, carpeta = por_nombre["RIT4H2MA 110"]
    assert fam == "Drive/04 - SISTEMAS_CC" and ldm._ruta_drive(carpeta) == "04 - SISTEMAS_CC/RIT4H2MA 110"
    f = ldm.escanear_producto("SISTEMAS_CC", "MDA100", por_nombre["MDA100"][1])
    assert f["estado"] == "leida" and f["archivo"] == "google:S2" and f["filas"] == 2
    assert "Google Drive, sin acceso directo en Z:" in f["detalle"] and f["via_acceso"].startswith("Google Drive: 04 - SISTEMAS_CC/MDA100/")
    g = ldm.escanear_producto(fam, "RIT4H2MA 110", carpeta)
    assert g["estado"] == "leida" and g["archivo"] == "google:S1"            # la revisión vigente (R1), no la anterior
    versiones, avisos = ldm.versiones_producto(carpeta)
    assert {v["archivo"] for v in versiones} == {"RIT4H2MA_L2V2R0", "RIT4H2MA_L2V2R1"}
    assert [v["archivo"] for v in versiones if v["vigente"]] == ["RIT4H2MA_L2V2R1"]
    assert avisos and "dos revisiones de la misma versión" in avisos[0]       # la misma regla que en Z:
    assert ldm.carpeta_de_codigo(ldm.indice_productos(docs), "RIT4H2MA")[0][0][1] == "RIT4H2MA 110"   # pase a azul y Lexa lo encuentran


def test_la_lista_de_drive_no_se_vuelve_a_leer_si_no_cambio(drv, monkeypatch):
    d, docs = drv
    from app import ldm
    carpeta = docs / "SISTEMAS_CC" / "Productos_Catalogo" / "MDA100"
    ldm.escanear_producto("SISTEMAS_CC", "MDA100", carpeta)
    llamadas, original = [], G.analizar
    monkeypatch.setattr(G, "analizar", lambda fid: llamadas.append(fid) or original(fid))
    ldm.escanear_producto("SISTEMAS_CC", "MDA100", carpeta)
    assert llamadas == []                                                # misma fecha de modificación en Drive: se reusa lo leído
    d.archivos["S2"]["mod"] = "2026-12-21T10:00:00.000Z"
    G._arbol.update(momento=0.0, datos=None)
    ldm.escanear_producto("SISTEMAS_CC", "MDA100", carpeta)
    assert llamadas == ["S2"]                                            # cambió: se vuelve a leer


def test_por_codigo_solo_si_una_carpeta_se_llama_como_el_codigo(drv):
    d, docs = drv
    from app import ldm
    d.archivos["P3"] = _carpeta("RDT4M2MA", "F1")
    d.archivos["S5"] = _hoja("RDT4M2MA_L1V1R0", "P3", "2026-12-01T10:00:00.000Z")
    cat = docs / "SISTEMAS_CC" / "Productos_Catalogo"
    (cat / "RDT4M2MA 24V DIN").mkdir()                        # en Drive la carpeta es solo el código: es el mismo producto
    (cat / "RIT4H2MA 220").mkdir()                            # en Drive hay «RIT4H2MA 110»: otro producto con el mismo código, no se mezcla
    assert ldm.escanear_producto("SISTEMAS_CC", "RDT4M2MA 24V DIN", cat / "RDT4M2MA 24V DIN")["archivo"] == "google:S5"
    assert ldm.escanear_producto("SISTEMAS_CC", "RIT4H2MA 220", cat / "RIT4H2MA 220")["estado"] == "sin_lista"
    nombres = [nom for _f, nom, _c in ldm._productos(docs)[0]]
    assert "RIT4H2MA 110" in nombres and "RDT4M2MA" not in nombres   # el de Drive sin pareja en Z: aparece aparte; el que tiene pareja, no


def test_la_vista_previa_avisa_lo_de_drive_que_no_se_va_a_mover(drv):
    d, docs = drv
    from app import limpieza
    out = limpieza.ejecutar(docs, "ing@x", None, dry_run=True)
    assert not [m for m in out["moved"] if m["file"].startswith("@Drive")]
    assert len(out["omitidos"]) == 2 and all("GOOGLE_ESCRIBIR" in o["motivo"] for o in out["omitidos"])


def test_sin_drive_completo_los_modulos_quedan_como_antes(drv, monkeypatch):
    d, docs = drv
    monkeypatch.setenv("GOOGLE_DRIVE_COMPLETO", "0")
    from app import ldm, limpieza
    prods, _ = ldm._productos(docs)
    assert [nom for _f, nom, _c in prods] == ["MDA100"]
    assert ldm.escanear_producto("SISTEMAS_CC", "MDA100", prods[0][2])["estado"] == "sin_lista"
    res = limpieza.analizar(docs, forzar=True)
    assert res["drive"] == {"activo": False} and not any(a["file"].startswith("@Drive") for a in res["acciones"])


# ------------------------------------------------------------------ revisiones y obsoletos en Drive
def _por_archivo(res):
    return {a["file"]: a for a in res["acciones"]}


def test_analisis_de_drive_con_las_mismas_reglas(drv):
    d, docs = drv
    from app import limpieza
    res = limpieza.analizar(docs, forzar=True)
    acc = _por_archivo(res)
    r0 = acc["@Drive/04 - SISTEMAS_CC/RIT4H2MA 110/RIT4H2MA_L2V2R0.gsheet"]
    assert r0["tipo"] == "revision" and r0["keep"] == "RIT4H2MA_L2V2R1.gsheet" and r0["url"].endswith("/S0")
    cp = acc["@Drive/04 - SISTEMAS_CC/MDA100/Copia de LDM-MDA100_L1V1R0.gsheet"]
    assert cp["tipo"] == "duplicado" and cp["keep"] == "LDM-MDA100_L1V1R0.gsheet"
    assert [v["file"] for v in res["vencidos"]] == ["@Drive/04 - SISTEMAS_CC/MDA100/OBSOLETO/MDA100_L1V0R0.gsheet"]
    assert res["drive"]["activo"] and res["drive"]["planillas"] == 5 and not res["drive"]["escritura"]
    assert not d.movidas and d.escrituras == 0                                # analizar no cambia nada


def test_sin_google_escribir_lo_de_drive_no_se_mueve(drv):
    d, docs = drv
    from app import limpieza
    res = limpieza.analizar(docs, forzar=True)
    ids = [a["id"] for a in res["acciones"]] + [v["id"] for v in res["vencidos"]]
    out = limpieza.ejecutar(docs, "ing@x", ids, dry_run=False)
    assert not out["moved"] and not out["vencidos"] and not out["errores"]
    assert len(out["omitidos"]) == 3 and all("GOOGLE_ESCRIBIR" in o["motivo"] for o in out["omitidos"])
    assert not d.movidas


def test_ejecutar_y_deshacer_en_drive(drv, monkeypatch):
    d, docs = drv
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "1")
    d.archivos["S9"] = _hoja("Copia de LDM-MDA100_L1V1R0", "FO", "2026-01-01T10:00:00.000Z")   # ya hay uno con ese nombre en OBSOLETO
    from app import limpieza
    res = limpieza.analizar(docs, forzar=True)
    venc = [v["id"] for v in res["vencidos"]]
    assert len(venc) == 1
    out = limpieza.ejecutar(docs, "ing@x", [a["id"] for a in res["acciones"]] + venc, dry_run=False)
    assert not out["errores"] and not out["omitidos"], out
    assert len(out["moved"]) == 2 and len(out["vencidos"]) == 1
    nueva = d.carpeta_de("S0")                                                 # OBSOLETO creada dentro de «RIT4H2MA 110»
    assert d.archivos[nueva]["name"] == "OBSOLETO" and d.archivos[nueva]["parents"] == ["P1"]
    assert d.carpeta_de("S3") == "FO" and d.archivos["S3"]["name"] == "Copia de LDM-MDA100_L1V1R0 (2)"     # no se pisa el que ya estaba
    pap = d.carpeta_de("S4")
    assert d.archivos[d.carpeta_de(pap)]["name"] == "Papelera SERVPORT" and d.archivos[pap]["name"] == out["limpieza"]
    assert not any(a["trashed"] for i, a in d.archivos.items() if i.startswith("S"))     # nada a la papelera de Google
    assert d.carpeta_de("S1") == "P1" and d.carpeta_de("S2") == "P2"           # lo vigente no se toca
    # todo vuelve a su lugar, con su nombre; la carpeta OBSOLETO que se creó y quedó vacía se saca
    r = limpieza.deshacer(out["limpieza"], "ing@x")
    assert r["completa"] and r["vueltos"] == 3
    assert d.carpeta_de("S0") == "P1" and d.carpeta_de("S3") == "P2" and d.archivos["S3"]["name"] == "Copia de LDM-MDA100_L1V1R0"
    assert d.carpeta_de("S4") == "FO" and d.archivos[nueva]["trashed"]
    with pytest.raises(ValueError):
        limpieza.deshacer(out["limpieza"], "ing@x")


def test_lo_que_cambio_en_drive_despues_de_analizar_no_se_mueve(drv, monkeypatch):
    d, docs = drv
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "1")
    from app import limpieza
    res = limpieza.analizar(docs, forzar=True)
    r0 = _por_archivo(res)["@Drive/04 - SISTEMAS_CC/RIT4H2MA 110/RIT4H2MA_L2V2R0.gsheet"]
    d.archivos["S0"]["mod"] = "2026-12-21T09:00:00.000Z"                     # alguien la editó mientras tanto
    out = limpieza.ejecutar(docs, "ing@x", [r0["id"]], dry_run=False)
    assert not out["moved"] and out["omitidos"] and "cambió" in out["omitidos"][0]["motivo"]
    assert d.carpeta_de("S0") == "P1"


def test_copias_distintas_en_drive_las_decide_una_persona(drv, monkeypatch):
    d, docs = drv
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "1")
    d.archivos["S3"]["hojas"][0]["celdas"][(2, 3)] = 9                         # la copia dice otra cantidad
    from app import limpieza
    res = limpieza.analizar(docs, forzar=True)
    assert "@Drive/04 - SISTEMAS_CC/MDA100/Copia de LDM-MDA100_L1V1R0.gsheet" not in _por_archivo(res)
    caso = next(c for c in res["conflictos"] if c["carpeta"] == "@Drive/04 - SISTEMAS_CC/MDA100")
    assert caso["comparable"] and all(f.get("url") for f in caso["archivos"])
    dif = limpieza.comparar(docs, caso["id"])
    assert dif["total_diferencias"] == 1 and dif["diferencias"][0]["celda"] == "C2"
    assert limpieza.archivo(docs, caso["archivos"][0]["rel"])["url"].startswith("https://docs.google.com/spreadsheets/d/")
    out = limpieza.ejecutar(docs, "ing@x", [], [{"id": caso["id"], "mantener": ["@Drive/04 - SISTEMAS_CC/MDA100/LDM-MDA100_L1V1R0.gsheet"]}], dry_run=False)
    assert len(out["decididos"]) == 1 and d.carpeta_de("S3") == "FO"


def test_la_papelera_del_portal_en_drive_no_entra_al_indice_ni_al_analisis(drv):
    d, docs = drv
    d.archivos["PAP"] = _carpeta("Papelera SERVPORT", "U1")
    d.archivos["S8"] = _hoja("RIT4H2MA_L2V2R0", "PAP", VIEJO)
    from app import engine, limpieza
    data, _ = engine.scan(docs)
    assert not [p for p in data if "Papelera SERVPORT" in str(p)]
    res = limpieza.analizar(docs, forzar=True)
    todo = [a["file"] for a in res["acciones"]] + [v["file"] for v in res["vencidos"]] + [f["rel"] for c in res["conflictos"] for f in c["archivos"]]
    assert not [x for x in todo if "Papelera SERVPORT" in x]


# ------------------------------------------------------------------ ritmo de Google Sheets
def test_las_consultas_a_sheets_se_espacian_y_las_de_drive_no(monkeypatch):
    esperas = []
    monkeypatch.setattr(G, "_dormir", lambda s: esperas.append(s))
    monkeypatch.setattr(G, "_token", lambda: "tok")
    monkeypatch.setattr(G, "_pedir_http", lambda *a, **k: (200, b"{}"))
    G._ritmo["ultimo"] = 0.0
    G._api("GET", G.SHEETS + "/X")
    G._api("GET", G.SHEETS + "/Y")
    assert len(esperas) == 1 and 0 < esperas[0] <= 60 / G.CONSULTAS_SHEETS_POR_MINUTO
    G._api("GET", G.DRIVE + "/files")
    assert len(esperas) == 1


def test_nombres_de_drive_que_windows_no_admite(drv, monkeypatch):
    d, docs = drv
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "1")
    d.archivos["P5"] = _carpeta("C:ABC 1/2", "F1")                  # «:» y «/» valen en Drive, no en una ruta de Windows
    d.archivos["S6"] = _hoja("ABC12_L1V1R0", "P5", "2026-10-01T10:00:00.000Z")
    d.archivos["S7"] = _hoja("ABC12_L1V1R1", "P5", "2026-11-01T10:00:00.000Z")
    from app import engine, limpieza
    res = limpieza.analizar(docs, forzar=True)
    a = _por_archivo(res)["@Drive/04 - SISTEMAS_CC/C_ABC 1_2/ABC12_L1V1R0.gsheet"]
    assert engine.es_de_drive(a["ruta"])
    out = limpieza.ejecutar(docs, "ing@x", [a["id"]], dry_run=False)
    assert len(out["moved"]) == 1 and d.archivos[d.carpeta_de("S6")]["parents"] == ["P5"]
    data, _ = engine.scan(docs)
    assert any(engine.to_rel(docs, p) == "@Drive/04 - SISTEMAS_CC/C_ABC 1_2/ABC12_L1V1R1.gsheet" for p in data)


def test_dos_planillas_con_el_mismo_nombre_en_drive_entran_las_dos(drv):
    d, docs = drv
    d.archivos["S2b"] = _hoja("LDM-MDA100_L1V1R0", "P2", "2026-12-11T10:00:00.000Z", {(1, 1): "Código", (2, 1): "UNICO77"})
    from app import engine, limpieza
    data, _ = engine.scan(docs)
    rels = {engine.to_rel(docs, p) for p in data}
    assert {"@Drive/04 - SISTEMAS_CC/MDA100/LDM-MDA100_L1V1R0.gsheet", "@Drive/04 - SISTEMAS_CC/MDA100/LDM-MDA100_L1V1R0 (2).gsheet"} <= rels
    assert [i["file"] for i in engine.search_full(docs, "UNICO77")["items"]] == ["@Drive/04 - SISTEMAS_CC/MDA100/LDM-MDA100_L1V1R0 (2).gsheet"]
    res = limpieza.analizar(docs, forzar=True)
    caso = next(c for c in res["conflictos"] if c["carpeta"] == "@Drive/04 - SISTEMAS_CC/MDA100")
    assert {f["rel"] for f in caso["archivos"]} >= {"@Drive/04 - SISTEMAS_CC/MDA100/LDM-MDA100_L1V1R0 (2).gsheet"}   # el mismo nombre en las dos pantallas
