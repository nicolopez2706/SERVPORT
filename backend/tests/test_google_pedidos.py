"""Fase 2 de Google: pedidos de cambio de código sobre Google Sheets con un Google de mentira que guarda estado (archivos, hojas, celdas, papelera).
Misma regla que los locales: respaldo, Control de cambios, rev (copia a OBSOLETO + renombrar), ver (copia nueva), inplace, verificación y revertir."""
import json
import re
import sys
import urllib.parse
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import google_drive as G  # noqa: E402
from app import google_pedidos as GP  # noqa: E402

HOJA_ID = "1PlanillaMDA100abcdefghijklmnopq"
CARPETA = "C_MDA100"


def _col(letras):
    n = 0
    for ch in letras:
        n = n * 26 + ord(ch) - 64
    return n


def _celda(a1):
    m = re.fullmatch(r"([A-Z]+)(\d+)", a1)
    return int(m.group(2)), _col(m.group(1))


class Drive:
    def __init__(self):
        self.n = 0
        self.archivos = {
            CARPETA: {"name": "MDA100", "mime": G.MIME_CARPETA, "parents": ["U1"], "trashed": False},
            HOJA_ID: {"name": "MDA100_L1V1R2_10-10-24", "mime": G.MIME_HOJA, "parents": [CARPETA], "trashed": False,
                      "hojas": [{"id": 0, "titulo": "Items", "celdas": {(1, 1): "Código", (1, 2): "Descripción", (1, 3): "Cantidad",
                                                                       (2, 1): "DIS206AA", (2, 2): "Disipador", (2, 3): 4,
                                                                       (3, 1): "OTRO01", (3, 2): "Otro", (3, 3): 1,
                                                                       (4, 1): "=A2", (4, 3): 2}}]},
        }
        self.escrituras = 0
        self.antes_de_escribir = None            # para simular que alguien cambia una celda en el medio

    def _nuevo(self, pref):
        self.n += 1
        return f"{pref}{self.n:04d}xxxxxxxxxxxxxxxxxxxxxxx"

    @staticmethod
    def _rango(r):
        hoja, _, a1 = r.rpartition("!")
        return hoja.strip("'").replace("''", "'"), a1

    def __call__(self, metodo, url, cuerpo=None, cab=None):
        u = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(u.query)
        path = u.path
        if u.netloc == "oauth2.googleapis.com":
            return 200, json.dumps({"access_token": "tok", "expires_in": 3600}).encode()
        body = json.loads(cuerpo) if cuerpo else {}
        if path.endswith("/export"):
            return 200, b"PK-xlsx"
        if q.get("alt") == ["media"]:
            return 200, self.archivos[path.rsplit("/", 1)[1]]["bytes"]
        m = re.fullmatch(r"/drive/v3/files/([^/]+)/copy", path)
        if m:
            src = self.archivos[m.group(1)]
            nid = self._nuevo("COPIA")
            self.archivos[nid] = json.loads(json.dumps({**src, "hojas": [{**h, "celdas": [[list(k), v] for k, v in h["celdas"].items()]} for h in src.get("hojas", [])]}))
            for h in self.archivos[nid].get("hojas", []):
                h["celdas"] = {tuple(k): v for k, v in h["celdas"]}
            self.archivos[nid].update(name=body["name"], parents=body["parents"], trashed=False)
            return 200, json.dumps({"id": nid}).encode()
        m = re.fullmatch(r"/drive/v3/files/([^/]+)", path)
        if m:
            a = self.archivos[m.group(1)]
            if metodo == "PATCH":
                if "name" in body:
                    a["name"] = body["name"]
                if "trashed" in body:
                    a["trashed"] = body["trashed"]
                return 200, b'{"id": "x"}'
            return 200, json.dumps({"id": m.group(1), "name": a["name"], "parents": a["parents"], "trashed": a["trashed"],
                                    "mimeType": a["mime"], "modifiedTime": a.get("mod", "t0")}).encode()
        if path == "/drive/v3/files" and metodo == "POST":
            nid = self._nuevo("CARP")
            self.archivos[nid] = {"name": body["name"], "mime": body["mimeType"], "parents": body["parents"], "trashed": False}
            return 200, json.dumps({"id": nid}).encode()
        if path == "/drive/v3/drives":
            return 200, json.dumps({"drives": [{"id": "U1", "name": "Doc_Productos"}]}).encode()
        if path == "/drive/v3/files" and "name =" not in q["q"][0]:        # mapa de la unidad
            return 200, json.dumps({"files": [{"id": i, "name": a["name"], "mimeType": a["mime"], "parents": a["parents"], "modifiedTime": a.get("mod", "t0")}
                                              for i, a in self.archivos.items() if not a["trashed"]]}).encode()
        if path == "/drive/v3/files":
            qq = q["q"][0]
            nombre = re.search(r"name = '((?:[^'\\]|\\.)*)'", qq).group(1)
            padre = re.search(r"'([^']+)' in parents", qq).group(1)
            mime = re.search(r"mimeType = '([^']+)'", qq)
            hall = [{"id": i, "name": a["name"]} for i, a in self.archivos.items()
                    if a["name"] == nombre and padre in a["parents"] and not a["trashed"] and (not mime or a["mime"] == mime.group(1))]
            return 200, json.dumps({"files": hall}).encode()
        m = re.fullmatch(r"/v4/spreadsheets/([^/:]+)", path)
        if m and metodo == "GET":
            a = self.archivos[m.group(1)]
            hojas = []
            for h in a["hojas"]:
                filas = []
                maxf = max([f for f, _ in h["celdas"]] or [0])
                for f in range(1, maxf + 1):
                    maxc = max([c for ff, c in h["celdas"] if ff == f] or [0])
                    vals = []
                    for c in range(1, maxc + 1):
                        v = h["celdas"].get((f, c))
                        color = h.get("colores", {}).get((f, c))
                        extra = {"effectiveFormat": {"backgroundColor": color}} if color else {}
                        if v is not None:
                            extra["formattedValue"] = str(v)
                        if v is None:
                            vals.append(extra)
                        elif isinstance(v, str) and v.startswith("="):
                            vals.append({"userEnteredValue": {"formulaValue": v}, **extra})
                        elif isinstance(v, (int, float)):
                            vals.append({"userEnteredValue": {"numberValue": float(v)}, **extra})
                        else:
                            vals.append({"userEnteredValue": {"stringValue": v}, **extra})
                    filas.append({"values": vals})
                hojas.append({"properties": {"sheetId": h["id"], "title": h["titulo"]}, "data": [{"rowData": filas}]})
            return 200, json.dumps({"sheets": hojas}).encode()
        m = re.fullmatch(r"/v4/spreadsheets/([^/:]+)/values:batchGet", path)
        if m:
            a = self.archivos[m.group(1)]
            if self.antes_de_escribir:
                self.antes_de_escribir(a)
            out = []
            for r in q["ranges"]:
                hoja, a1 = self._rango(r)
                h = next(x for x in a["hojas"] if x["titulo"] == hoja)
                v = h["celdas"].get(_celda(a1))
                out.append({"values": [[v]]} if v is not None else {})
            return 200, json.dumps({"valueRanges": out}).encode()
        m = re.fullmatch(r"/v4/spreadsheets/([^/:]+)/values:batchUpdate", path)
        if m:
            self.escrituras += 1
            a = self.archivos[m.group(1)]
            a["mod"] = f"t{self.escrituras}"
            assert body["valueInputOption"] == "RAW"
            for d in body["data"]:
                hoja, a1 = self._rango(d["range"])
                h = next(x for x in a["hojas"] if x["titulo"] == hoja)
                f, c = _celda(a1.split(":")[0])
                for j, v in enumerate(d["values"][0]):
                    if v == "":
                        h["celdas"].pop((f, c + j), None)
                    else:
                        h["celdas"][(f, c + j)] = v
            return 200, b"{}"
        m = re.fullmatch(r"/v4/spreadsheets/([^/:]+):batchUpdate", path)
        if m:
            a = self.archivos[m.group(1)]
            replies = []
            for rq in body["requests"]:
                if "addSheet" in rq:
                    sid = max(h["id"] for h in a["hojas"]) + 1
                    a["hojas"].append({"id": sid, "titulo": rq["addSheet"]["properties"]["title"], "celdas": {}})
                    replies.append({"addSheet": {"properties": {"sheetId": sid}}})
                elif "deleteSheet" in rq:
                    a["hojas"] = [h for h in a["hojas"] if h["id"] != rq["deleteSheet"]["sheetId"]]
                    replies.append({})
                elif "repeatCell" in rq:
                    rg = rq["repeatCell"]["range"]
                    h = next(x for x in a["hojas"] if x["id"] == rg["sheetId"])
                    bg = rq["repeatCell"]["cell"]["userEnteredFormat"].get("backgroundColor")
                    k = (rg["startRowIndex"] + 1, rg["startColumnIndex"] + 1)
                    if bg:
                        h.setdefault("colores", {})[k] = bg
                    else:
                        h.setdefault("colores", {}).pop(k, None)
                    replies.append({})
                elif "deleteDimension" in rq:
                    rg = rq["deleteDimension"]["range"]
                    h = next(x for x in a["hojas"] if x["id"] == rg["sheetId"])
                    fila = rg["startIndex"] + 1
                    h["celdas"] = {((f if f < fila else f - 1), c): v for (f, c), v in h["celdas"].items() if f != fila}
                    replies.append({})
            return 200, json.dumps({"replies": replies}).encode()
        return 404, b"{}"

    def celdas(self, fid, hoja="Items"):
        return next(h for h in self.archivos[fid]["hojas"] if h["titulo"] == hoja)["celdas"]

    def vivos(self, nombre):
        return [i for i, a in self.archivos.items() if a["name"] == nombre and not a["trashed"]]


@pytest.fixture()
def drv(tmp_path, monkeypatch):
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    f = tmp_path / "cuenta.json"
    f.write_text(json.dumps({"type": "service_account", "client_email": "robot@p.iam.gserviceaccount.com", "private_key": pem}))
    monkeypatch.setenv("GOOGLE_CREDENCIALES", str(f))
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "1")
    G._tok.update(valor="", vence=0)
    d = Drive()
    monkeypatch.setattr(G, "_pedir_http", d)
    monkeypatch.setattr(G, "_dormir", lambda s: None)
    return d


def _destino(links, p):
    """Adónde apunta un .lnk. En Windows, cuando el destino no existe (G: de prueba), Windows guarda el acceso de una forma que el lector propio no
    entiende y el portal lo lee pidiéndoselo a Windows (es lo mismo que hace el recorrido de carpetas con los «ilegibles»)."""
    raws = links.read_link(p)["raws"]
    return raws[0] if raws else links.ps_read([p]).get(str(p), "")


def _f(docs):
    return {"file": "MODULOS/MDA100/MDA100_L1V1R2_10-10-24.gsheet",
            "google": {"id": HOJA_ID, "drive": "06 - MODULOS/MDA/MDA100/MDA100_L1V1R2_10-10-24",
                       "lnks": [{"lnk": str(docs / "MODULOS/MDA100/MDA100_L1V1R2_10-10-24.gsheet - Acceso directo.lnk"),
                                 "raw": r"G:\Unidades compartidas\Doc_Productos\06 - MODULOS\MDA\MDA100\MDA100_L1V1R2_10-10-24.gsheet", "kind": "lnk"},
                                {"lnk": str(docs / "AREAS/web.url"), "raw": "https://docs.google.com/spreadsheets/d/" + HOJA_ID, "kind": "url"}]}}


ENTRADA = {"why": "prueba", "by": "Luca", "auth": "Priscila", "date": "21/12/2026", "order": "#7"}


def test_sin_google_escribir_no_se_toca_nada(drv, tmp_path, monkeypatch):
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "0")
    with pytest.raises(G.NoConfigurado):
        GP.trabajar(tmp_path, _f(tmp_path), {"from": "DIS206AA", "to": "DIS206BA"}, "rev", tmp_path / "bk", None, ENTRADA)
    assert drv.escrituras == 0


def test_revision_copia_a_obsoleto_edita_y_renombra(drv, tmp_path):
    tipo, rel, info, n = GP.trabajar(tmp_path, _f(tmp_path), {"from": "DIS206AA", "to": "DIS206BA", "rev_mode": "rev"}, "rev", tmp_path / "bk", 2.0, ENTRADA)
    assert tipo == "done" and n == 1 and Path(info["bk"]).read_bytes() == b"PK-xlsx"
    c = drv.celdas(HOJA_ID)
    assert c[(2, 1)] == "DIS206BA" and c[(2, 3)] == 8 and c[(4, 1)] == "=A2"          # la fórmula no se toca (igual que en .xlsx)
    assert drv.archivos[HOJA_ID]["name"] == "MDA100_L1V1R3_" + __import__("datetime").date.today().strftime("%d-%m-%y")
    obs = [i for i, a in drv.archivos.items() if a["name"] == "OBSOLETO" and a["mime"] == G.MIME_CARPETA]
    assert len(obs) == 1
    copia = info["google"]["copia"]
    assert drv.archivos[copia]["parents"] == obs and drv.archivos[copia]["name"] == "MDA100_L1V1R2_10-10-24"
    assert drv.celdas(copia)[(2, 1)] == "DIS206AA"                                     # en OBSOLETO queda como estaba
    ctl = drv.celdas(HOJA_ID, "Control de cambios")
    assert ctl[(1, 1)] == "Revisión" and ctl[(2, 1)] == "L1V1R3" and ctl[(2, 7)] == "#7" and "DIS206AA por DIS206BA" in ctl[(2, 2)]
    assert info["new"].endswith("MDA100_L1V1R3_" + __import__("datetime").date.today().strftime("%d-%m-%y") + ".gsheet")
    assert [v["lnk"] for v in GP.via_de(_f(tmp_path)["google"])] == [_f(tmp_path)["google"]["lnks"][0]["lnk"]]   # el .url no se reapunta

    GP.restaurar(info)
    c = drv.celdas(HOJA_ID)
    assert c[(2, 1)] == "DIS206AA" and c[(2, 3)] == 4 and drv.archivos[HOJA_ID]["name"] == "MDA100_L1V1R2_10-10-24"
    assert drv.archivos[copia]["trashed"] and "Control de cambios" not in [h["titulo"] for h in drv.archivos[HOJA_ID]["hojas"]]


def test_revision_reemplaza_la_copia_que_ya_estaba_en_obsoleto_y_revertir_la_devuelve(drv, tmp_path):
    vieja = G.copiar(G.carpeta(CARPETA, "OBSOLETO", crear=True), "x", CARPETA) if False else None
    obs = G.carpeta(CARPETA, "OBSOLETO", crear=True)
    vieja = G.copiar(HOJA_ID, "MDA100_L1V1R2_10-10-24", obs)
    _, _, info, _ = GP.trabajar(tmp_path, _f(tmp_path), {"from": "DIS206AA", "to": "DIS206BA"}, "rev", tmp_path / "bk", None, ENTRADA)
    assert drv.archivos[vieja]["trashed"] and info["obs_overwrote"]
    GP.restaurar(info)
    assert not drv.archivos[vieja]["trashed"]


def test_version_crea_copia_y_no_toca_la_vigente(drv, tmp_path):
    _, _, info, n = GP.trabajar(tmp_path, _f(tmp_path), {"from": "DIS206AA", "to": "DIS206BA"}, "ver", tmp_path / "bk", None, ENTRADA)
    nueva = info["google"]["copia"]
    assert drv.celdas(HOJA_ID)[(2, 1)] == "DIS206AA" and drv.archivos[HOJA_ID]["name"] == "MDA100_L1V1R2_10-10-24"
    assert drv.celdas(nueva)[(2, 1)] == "DIS206BA" and drv.archivos[nueva]["name"].startswith("MDA100_L1V2R0_")
    assert drv.celdas(nueva, "Control de cambios")[(2, 1)] == "L1V2R0"
    GP.restaurar(info)
    assert drv.archivos[nueva]["trashed"]


def test_sugerencias_en_el_lugar(drv, tmp_path):
    _, _, info, n = GP.trabajar(tmp_path, _f(tmp_path), {"code": "DIS206AA", "alts": ["DIS207AA"]}, "inplace", tmp_path / "bk", None, ENTRADA)
    c = drv.celdas(HOJA_ID)
    assert n == 1 and c[(1, 4)] == "Sugerencias" and c[(2, 4)] == "DIS207AA" and drv.archivos[HOJA_ID]["name"] == "MDA100_L1V1R2_10-10-24"
    GP.restaurar(info)
    c = drv.celdas(HOJA_ID)
    assert (1, 4) not in c and (2, 4) not in c
    tipo, *_ = GP.trabajar(tmp_path, _f(tmp_path), {"code": "NOHAY01", "alts": ["X1"]}, "inplace", tmp_path / "bk", None, ENTRADA)
    assert tipo == "unchanged"


def test_si_alguien_cambio_la_celda_no_se_toca_nada(drv, tmp_path):
    drv.antes_de_escribir = lambda a: a["hojas"][0]["celdas"].__setitem__((2, 1), "CAMBIADO1")
    with pytest.raises(G.ConflictoEdicion):
        GP.trabajar(tmp_path, _f(tmp_path), {"from": "DIS206AA", "to": "DIS206BA"}, "rev", tmp_path / "bk", None, ENTRADA)
    assert drv.escrituras == 0 and drv.archivos[HOJA_ID]["name"] == "MDA100_L1V1R2_10-10-24"
    assert all(a["trashed"] for i, a in drv.archivos.items() if i.startswith("COPIA"))          # la copia a OBSOLETO se deshizo


def test_control_de_cambios_existente_agrega_fila(drv, tmp_path):
    drv.archivos[HOJA_ID]["hojas"].append({"id": 5, "titulo": "Control de cambios", "celdas": {(1, 1): "Revisión", (2, 1): "L1V1R2"}})
    _, _, info, _ = GP.trabajar(tmp_path, _f(tmp_path), {"from": "DIS206AA", "to": "DIS206BA"}, "rev", tmp_path / "bk", None, ENTRADA)
    assert drv.celdas(HOJA_ID, "Control de cambios")[(3, 1)] == "L1V1R3"
    GP.restaurar(info)
    ctl = drv.celdas(HOJA_ID, "Control de cambios")
    assert (3, 1) not in ctl and ctl[(2, 1)] == "L1V1R2"


# ------------------------------------------------------------------ de punta a punta: pedido aprobado y revertido desde services
@pytest.fixture()
def portal(drv, tmp_path, monkeypatch):
    docs, data = tmp_path / "docs", tmp_path / "data"
    monkeypatch.setenv("DOCS_ROOT", str(docs)); monkeypatch.setenv("DATA_DIR", str(data))
    from app import db, engine, links, services
    from app.security import hash_password
    engine.reset_cache()
    G._arbol.update(momento=0.0, datos=None)
    db.init_db()
    con = db.connect()
    for e, n, r in [("ing@x", "Luca", "Ingeniería"), ("ger@x", "Priscila", "Gerencia")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, r, hash_password("clave1234")))
    con.commit(); con.close()
    raw = r"G:\Unidades compartidas\Doc_Productos\MDA100\MDA100_L1V1R2_10-10-24.gsheet"
    lnk = docs / "MODULOS/MDA100/MDA100_L1V1R2_10-10-24.gsheet - Acceso directo.lnk"
    lnk.parent.mkdir(parents=True)
    lnk.write_bytes(links.build_lnk(raw))
    yield services, engine, links, docs
    engine.reset_cache()


def test_pedido_de_punta_a_punta_en_google(portal, drv):
    services, engine, links, docs = portal
    ing, ger = services.get_user("ing@x"), services.get_user("ger@x")
    pv = services.preview(ing, {"from": "DIS206AA", "to": "DIS206BA"})
    assert pv["sim"]["google_files"] == 1 and pv["sim"]["google_escribir"] and not any("GOOGLE_ESCRIBIR" in w for w in pv["warnings"])
    o = services.create_order(ing, "codigo", {"from": "DIS206AA", "to": "DIS206BA", "rev_mode": "rev", "reason": "prueba"})
    r = services.approve(ger, o["id"])
    assert r["status"] == "completado", services.get_order(ger, o["id"])["result"]
    hoy = __import__("datetime").date.today().strftime("%d-%m-%y")
    assert drv.celdas(HOJA_ID)[(2, 1)] == "DIS206BA" and drv.archivos[HOJA_ID]["name"] == f"MDA100_L1V1R3_{hoy}"
    nuevo_lnk = docs / f"MODULOS/MDA100/MDA100_L1V1R3_{hoy}.gsheet - Acceso directo.lnk"
    assert nuevo_lnk.exists() and _destino(links, nuevo_lnk).endswith(f"MDA100_L1V1R3_{hoy}.gsheet")     # el acceso directo se reapuntó
    res = services.get_order(ger, o["id"])["result"]
    assert res["links_updated"] == 1 and res["done"][0]["google"]["copia"]

    services.revert(ger, o["id"])
    assert drv.celdas(HOJA_ID)[(2, 1)] == "DIS206AA" and drv.archivos[HOJA_ID]["name"] == "MDA100_L1V1R2_10-10-24"
    assert not nuevo_lnk.exists() and (docs / "MODULOS/MDA100/MDA100_L1V1R2_10-10-24.gsheet - Acceso directo.lnk").exists()
    assert drv.archivos[res["done"][0]["google"]["copia"]]["trashed"]


# ------------------------------------------------------------------ cruce con Magnus sobre una lista de Google Sheets
AMARILLO = {"red": 1, "green": 1, "blue": 0}
NARANJA = {"red": 1, "green": 0.75, "blue": 0}


def _items(*filas):
    return [dict({"ruta": "google:" + HOJA_ID, "detalle": "", "producto": "MDA100", "codigo_nuevo": ""}, **x) for x in filas]


def test_cruce_en_google_quita_amarillo_y_corrige_codigo(drv, tmp_path):
    h = drv.archivos[HOJA_ID]["hojas"][0]
    h["colores"] = {(2, 1): AMARILLO, (2, 2): AMARILLO, (3, 1): AMARILLO, (4, 3): NARANJA}
    items = _items({"tipo": "quitar", "fila": 2, "codigo": "DIS206AA"},
                   {"tipo": "cambiar", "fila": 3, "codigo": "OTRO01", "codigo_nuevo": "OTRO02"},
                   {"tipo": "quitar", "fila": 4, "codigo": "=A2"})
    tipo, rel, info, n = GP.trabajar_cruce(tmp_path, {"file": "MODULOS/MDA100/MDA100_L1V1R2_10-10-24.gsheet"}, items, tmp_path / "bk", ENTRADA)
    assert tipo == "done" and drv.archivos[HOJA_ID]["name"] == "MDA100_L1V1R2_10-10-24"          # mismo nombre (como los locales)
    assert h["celdas"][(3, 1)] == "OTRO02" and not h["colores"].get((2, 1)) and not h["colores"].get((3, 1))
    assert h["colores"][(4, 3)] == NARANJA and any(o["fila"] == 4 for o in info["filas_omitidas"])     # la naranja no se toca
    assert drv.celdas(HOJA_ID, "Control de cambios")[(2, 2)].startswith("Cruce con Magnus")
    GP.restaurar(info)
    assert h["celdas"][(3, 1)] == "OTRO01" and h["colores"][(2, 1)] == AMARILLO and h["colores"][(3, 1)] == AMARILLO


def test_cruce_en_google_no_toca_una_fila_que_cambio(drv, tmp_path):
    h = drv.archivos[HOJA_ID]["hojas"][0]
    h["colores"] = {(2, 1): AMARILLO}
    with pytest.raises(ValueError, match="no se tocó ninguna fila"):
        GP.trabajar_cruce(tmp_path, {"file": "X/x.gsheet"}, _items({"tipo": "quitar", "fila": 2, "codigo": "OTRO99"}), tmp_path / "bk", ENTRADA)
    assert drv.escrituras == 0 and h["colores"] == {(2, 1): AMARILLO}


def test_cruce_ofrece_google_solo_con_la_edicion_prendida(drv, monkeypatch):
    from app import cruce_ejecutar as CE
    assert CE.motivo_no_ejecutable("google:" + HOJA_ID) == ""
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "0")
    assert "GOOGLE_ESCRIBIR" in CE.motivo_no_ejecutable("google:" + HOJA_ID)


# ------------------------------------------------------------------ accesos directos a Google Sheets revisados como los locales
def test_accesos_directos_a_google_se_revisan_y_reparan(portal, drv, tmp_path):
    services, engine, links, docs = portal
    estado = lambda: {Path(i["lnk"]).name: i for i in engine.links_report(docs)["items"]}["MDA100_L1V1R2_10-10-24.gsheet - Acceso directo.lnk"]
    assert estado()["status"] == "ok"
    drv.archivos["NUEVA_R3xxxxxxxxxxxxxxxxxxxxxxxx"] = {"name": "MDA100_L1V1R3_01-01-27", "mime": G.MIME_HOJA, "parents": [CARPETA], "trashed": False, "hojas": []}
    G._arbol.update(momento=0.0)
    e = estado()
    assert e["status"] == "desactualizado" and "MDA100_L1V1R3_01-01-27" in e["note"]
    r = engine.repair_links(docs, tmp_path / "bk_accesos", dry_run=False)
    assert r["fixed"] and _destino(links, docs / "MODULOS/MDA100/MDA100_L1V1R2_10-10-24.gsheet - Acceso directo.lnk").endswith("MDA100_L1V1R3_01-01-27.gsheet")
    drv.archivos["NUEVA_R3xxxxxxxxxxxxxxxxxxxxxxxx"]["trashed"] = True
    drv.archivos[HOJA_ID]["trashed"] = True
    G._arbol.update(momento=0.0)
    assert estado()["status"] == "roto"


def test_sin_credenciales_los_accesos_a_google_quedan_sin_revisar(portal, drv, monkeypatch):
    services, engine, links, docs = portal
    monkeypatch.delenv("GOOGLE_CREDENCIALES")
    items = {Path(i["lnk"]).name: i for i in engine.links_report(docs)["items"]}
    assert items["MDA100_L1V1R2_10-10-24.gsheet - Acceso directo.lnk"]["status"] == "drive"


def test_inventario_de_drive_solo_lee(drv, tmp_path, monkeypatch, capsys):
    import inventario_drive
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    drv.archivos["OBSC"] = {"name": "OBSOLETO", "mime": G.MIME_CARPETA, "parents": [CARPETA], "trashed": False, "mod": "2010-01-01T00:00:00Z"}
    drv.archivos["VIEJA"] = {"name": "MDA100_L1V1R0_01-01-10", "mime": G.MIME_HOJA, "parents": ["OBSC"], "trashed": False, "mod": "2010-01-01T00:00:00Z"}
    drv.archivos["R1"] = {"name": "MDA100_L1V1R1_01-01-20", "mime": G.MIME_HOJA, "parents": [CARPETA], "trashed": False, "mod": "2020-01-01T00:00:00Z"}
    inventario_drive.main()
    out = capsys.readouterr().out
    assert "Carpetas obsoletas (nombre con «obsolet» u «obs»): 1" in out and "más de una revisión fuera de OBSOLETO: 1" in out
    assert "dentro de carpetas obsoletas: 1" in out and drv.escrituras == 0
    assert (tmp_path / "data" / "informes_ldm" / "inventario_drive.csv").exists()


# ------------------------------------------------------------------ toda la unidad de Drive en el índice (carpeta virtual @Drive)
def _xlsx(filas):
    import io
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "Items"
    for f in filas:
        ws.append(f)
    b = io.BytesIO(); wb.save(b)
    return b.getvalue()


def _unidad_con_sueltas(drv):
    drv.archivos["SUELTA_ID_xxxxxxxxxxxxxxxxxxxxxx"] = {"name": "MDA200_L1V1R0_01-01-26", "mime": G.MIME_HOJA, "parents": [CARPETA], "trashed": False,
                                                        "hojas": [{"id": 0, "titulo": "Items", "celdas": {(1, 1): "Código", (2, 1): "DIS206AA", (2, 2): "Disipador"}}]}
    drv.archivos["SUBIDA_ID_xxxxxxxxxxxxxxxxxxxxxx"] = {"name": "MDA300_L1V1R0_01-01-26.xlsx", "mime": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                                        "parents": [CARPETA], "trashed": False, "bytes": _xlsx([["Codigo", "Descripcion"], ["DIS206AA", "Disipador"], ["SOLOSUB1", "x"]])}
    drv.archivos["OBS_C"] = {"name": "OBSOLETO", "mime": G.MIME_CARPETA, "parents": [CARPETA], "trashed": False}
    drv.archivos["VIEJA_ID_xxxxxxxxxxxxxxxxxxxxxxx"] = {"name": "MDA200_L1V0R9_01-01-20", "mime": G.MIME_HOJA, "parents": ["OBS_C"], "trashed": False,
                                                        "hojas": [{"id": 0, "titulo": "Items", "celdas": {(1, 1): "DIS206AA"}}]}


def test_toda_la_unidad_entra_al_indice(portal, drv, monkeypatch):
    services, engine, links, docs = portal
    _unidad_con_sueltas(drv)
    data, skipped = engine.scan(docs)
    rels = sorted(engine.to_rel(docs, p) for p in data if engine.es_google(p))
    assert rels == ["@Drive/MDA100/MDA200_L1V1R0_01-01-26.gsheet", "@Drive/MDA100/MDA300_L1V1R0_01-01-26.xlsx",
                    "MODULOS/MDA100/MDA100_L1V1R2_10-10-24.gsheet"]                     # la del acceso directo no se repite; OBSOLETO no entra
    assert [i["file"] for i in engine.search_full(docs, "SOLOSUB1")["items"]] == ["@Drive/MDA100/MDA300_L1V1R0_01-01-26.xlsx"]
    assert engine.from_rel(docs, "@Drive/MDA100/x.gsheet") == engine.drive_base() / "MDA100" / "x.gsheet"
    monkeypatch.setenv("GOOGLE_DRIVE_COMPLETO", "0")
    data, _ = engine.scan(docs)
    assert sorted(engine.to_rel(docs, p) for p in data if engine.es_google(p)) == ["MODULOS/MDA100/MDA100_L1V1R2_10-10-24.gsheet"]


def test_sin_z_igual_se_indexa_drive(drv, tmp_path, monkeypatch):
    from app import engine
    monkeypatch.setenv("DOCS_ROOT", str(tmp_path / "no_existe")); monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    engine.reset_cache(); G._arbol.update(momento=0.0, datos=None)
    data, _ = engine.scan(tmp_path / "no_existe")
    assert [engine.to_rel(tmp_path / "no_existe", p) for p in data] == ["@Drive/MDA100/MDA100_L1V1R2_10-10-24.gsheet"]
    engine.reset_cache()


def test_pedido_en_drive_sin_acceso_directo(portal, drv):
    services, engine, links, docs = portal
    _unidad_con_sueltas(drv)
    ing, ger = services.get_user("ing@x"), services.get_user("ger@x")
    o = services.create_order(ing, "codigo", {"from": "DIS206AA", "to": "DIS206BA", "rev_mode": "rev", "reason": "prueba"})
    assert "@Drive/MDA100" in o["sim"]["folders"]
    r = services.approve(ger, o["id"])
    res = services.get_order(ger, o["id"])["result"]
    assert r["status"] == "parcial"                                                       # la .xlsx subida a Drive todavía no se modifica
    assert {Path(d["file"]).name for d in res["done"]} == {"MDA100_L1V1R2_10-10-24.gsheet", "MDA200_L1V1R0_01-01-26.gsheet"}
    assert [Path(x["file"]).name for x in res["failed"]] == ["MDA300_L1V1R0_01-01-26.xlsx"] and "subida" in json.dumps(res["failed"], ensure_ascii=False)
    assert drv.celdas("SUELTA_ID_xxxxxxxxxxxxxxxxxxxxxx")[(2, 1)] == "DIS206BA" and drv.archivos["SUELTA_ID_xxxxxxxxxxxxxxxxxxxxxx"]["name"].startswith("MDA200_L1V1R1_")
