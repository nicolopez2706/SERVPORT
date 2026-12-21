"""Fase 1 de Google: las planillas de Google Sheets (accesos directos de Z:) entran al índice como una planilla más, con un Google de mentira.
Búsqueda, códigos, simulación de pedidos y aviso de que todavía no se modifican desde un pedido. Nada escribe en Google."""
import json
import sys
import urllib.parse
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

RAIZ_G = r"G:\Unidades compartidas\Doc_Productos"
HOJA = "1HojaGoogleMDA100abcdefghijklmnop"


class Google:
    """Unidad «Doc_Productos» con 06 - MODULOS/MDA100/LDM-MDA100 (planilla) y una planilla fuera del mapa."""

    def __init__(self):
        self.llamadas, self.modificado = [], "2026-12-20T10:00:00.000Z"
        self.filas = {HOJA: [["Código", "Descripción", "Cantidad"], ["DIS206AA", "Disipador", "4"], ["SOLOGOO1", "Solo en Google", "1"]]}
        self.falla = set()

    def __call__(self, metodo, url, cuerpo=None, cab=None):
        u = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(u.query)
        self.llamadas.append((metodo, u.path))
        assert metodo == "GET" or u.netloc == "oauth2.googleapis.com", "la fase 1 no escribe en Google"
        if u.netloc == "oauth2.googleapis.com":
            return 200, json.dumps({"access_token": "tok", "expires_in": 3600}).encode()
        if u.path == "/drive/v3/drives":
            return 200, json.dumps({"drives": [{"id": "U1", "name": "Doc_Productos"}]}).encode()
        if u.path == "/drive/v3/files":
            assert q["driveId"] == ["U1"]
            return 200, json.dumps({"files": [
                {"id": "C1", "name": "06 - MODULOS", "mimeType": "application/vnd.google-apps.folder", "parents": ["U1"]},
                {"id": "C2", "name": "MDA", "mimeType": "application/vnd.google-apps.folder", "parents": ["C1"]},
                {"id": "C3", "name": "MDA100", "mimeType": "application/vnd.google-apps.folder", "parents": ["C2"]},
                {"id": HOJA, "name": "LDM-MDA100", "mimeType": "application/vnd.google-apps.spreadsheet", "parents": ["C3"],
                 "modifiedTime": self.modificado}]}).encode()
        if u.path.startswith("/drive/v3/files/"):
            fid = u.path.rsplit("/", 1)[1]
            return 200, json.dumps({"id": fid, "name": "Externa", "mimeType": "application/vnd.google-apps.spreadsheet", "modifiedTime": "2026-01-01T00:00:00Z"}).encode()
        if u.path.startswith("/v4/spreadsheets/"):
            fid = u.path.rsplit("/", 1)[1]
            if fid in self.falla:
                return 403, json.dumps({"error": {"message": "sin permiso"}}).encode()
            filas = self.filas.get(fid, [["Código"], ["EXT001AA"]])
            datos = [{"values": [{"userEnteredValue": {"stringValue": t}} for t in f]} for f in filas]
            return 200, json.dumps({"sheets": [{"properties": {"title": "Items"}, "data": [{"rowData": datos}]},
                                               {"properties": {"title": "Control de cambios"}, "data": [{"rowData": [{"values": [{"userEnteredValue": {"stringValue": "DIS206AA"}}]}]}]}]}).encode()
        return 404, b"{}"

    def lecturas(self):
        return sum(1 for m, p in self.llamadas if p.startswith("/v4/spreadsheets/"))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    docs, data = tmp_path / "docs", tmp_path / "data"
    monkeypatch.setenv("DOCS_ROOT", str(docs)); monkeypatch.setenv("DATA_DIR", str(data))
    from app import db, engine, google_drive as G, links, services
    from app.security import hash_password
    engine.reset_cache()
    G._arbol.update(momento=0.0, datos=None)
    db.init_db()
    con = db.connect()
    for e, n, r in [("ing@x", "Luca", "Ingeniería"), ("ger@x", "Priscila", "Gerencia")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, r, hash_password("clave1234")))
    con.commit(); con.close()
    p = docs / "MODULOS/MDA100/MDA100_L1V1R0_14-07-22.xlsx"; p.parent.mkdir(parents=True)
    wb = Workbook(); ws = wb.active; ws.title = "Items"
    ws.append(["Codigo", "Descripcion", "Cantidad"]); ws.append(["DIS206AA", "Disipador", 4]); wb.save(p)
    (docs / "MODULOS/MDA100/LDM-MDA100.gsheet - Acceso directo.lnk").write_bytes(links.build_lnk(RAIZ_G + r"\06 - MODULOS\MDA\MDA100\LDM-MDA100.gsheet"))
    goo = Google()
    monkeypatch.setattr(G, "_pedir_http", goo)
    monkeypatch.setattr(G, "_dormir", lambda s: None)
    yield engine, services, G, goo, docs, tmp_path
    engine.reset_cache()


@pytest.fixture()
def cred(env, monkeypatch):
    engine, services, G, goo, docs, tmp_path = env
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    f = tmp_path / "cuenta.json"
    f.write_text(json.dumps({"type": "service_account", "client_email": "robot@p.iam.gserviceaccount.com", "private_key": pem}))
    monkeypatch.setenv("GOOGLE_CREDENCIALES", str(f))
    G._tok.update(valor="", vence=0)
    return env


def _archivos(sim):
    return {Path(f["file"]).name: f for fs in sim["folders"].values() for f in fs}


def test_sin_credenciales_no_entra_google_ni_se_consulta(env):
    engine, services, G, goo, docs, _ = env
    data, _ = engine.scan(docs)
    assert not [p for p in data if engine.es_google(p)] and not goo.llamadas
    sim = engine.simulate(docs, "DIS206AA")
    assert sim["drive_files"] == 1 and sim["google_files"] == 0          # como antes: se avisa la gemela


def test_la_planilla_de_google_entra_al_indice(cred):
    engine, services, G, goo, docs, _ = cred
    r = engine.search_full(docs, "SOLOGOO1")
    assert [i["file"] for i in r["items"]] == ["MODULOS/MDA100/LDM-MDA100.gsheet"]
    sim = engine.simulate(docs, "DIS206AA")
    a = _archivos(sim)
    assert set(a) == {"MDA100_L1V1R0_14-07-22.xlsx", "LDM-MDA100.gsheet"} and sim["google_files"] == 1
    assert a["LDM-MDA100.gsheet"]["google"]["id"] == HOJA and a["LDM-MDA100.gsheet"]["google"]["url"].endswith(HOJA)
    assert "drive" not in a["MDA100_L1V1R0_14-07-22.xlsx"]                # la gemela ya está como planilla propia
    assert a["LDM-MDA100.gsheet"]["cells"] == [["Items", "A2"]]           # la hoja «Control de cambios» no entra
    assert "SOLOGOO1" in engine.code_usage(docs)
    _, _, d = engine._scan_snap(docs)
    g = engine.google_de(d, docs / "MODULOS/MDA100/LDM-MDA100.gsheet")
    assert g["drive"] == "06 - MODULOS/MDA/MDA100/LDM-MDA100" and len(g["lnks"]) == 1


def test_solo_se_relee_lo_que_cambio_en_drive(cred):
    engine, services, G, goo, docs, _ = cred
    engine.scan(docs)
    assert goo.lecturas() == 1
    G._arbol.update(momento=0.0)
    engine.scan(docs)
    assert goo.lecturas() == 1                                            # misma fecha de modificación: sale del caché
    goo.modificado = "2026-12-21T09:00:00.000Z"
    goo.filas[HOJA][2][0] = "NUEVO001"
    G._arbol.update(momento=0.0)
    data, _ = engine.scan(docs)
    assert goo.lecturas() == 2 and any(t == "NUEVO001" for p, c in data.items() if engine.es_google(p) for _, _, t in c)


def test_dos_accesos_a_la_misma_planilla_entran_una_vez(cred):
    engine, services, G, goo, docs, _ = cred
    from app import links
    (docs / "AREAS").mkdir()
    (docs / "AREAS/Copia.lnk").write_bytes(links.build_lnk(RAIZ_G + r"\06 - MODULOS\MDA\MDA100\LDM-MDA100.gsheet"))
    data, _, d = engine._scan_snap(docs)
    assert len([p for p in data if engine.es_google(p)]) == 1 and goo.lecturas() == 1
    g = next(iter(d["google"].values()))
    assert len(g["lnks"]) == 2


def test_si_google_no_deja_leer_queda_en_omitidos_con_el_motivo(cred):
    engine, services, G, goo, docs, _ = cred
    goo.falla.add(HOJA)
    data, skipped = engine.scan(docs)
    assert not [p for p in data if engine.es_google(p)]
    s = next(x for x in skipped if x["file"].endswith("LDM-MDA100.gsheet"))
    assert s["why"].startswith("Google Sheets:") and "sin permiso" in s["why"]


def test_google_indice_0_lo_apaga(cred, monkeypatch):
    engine, services, G, goo, docs, _ = cred
    monkeypatch.setenv("GOOGLE_INDICE", "0")
    data, _ = engine.scan(docs)
    assert not [p for p in data if engine.es_google(p)] and goo.lecturas() == 0


def test_con_la_edicion_apagada_el_pedido_avisa_y_deja_google_pendiente(cred):
    engine, services, G, goo, docs, _ = cred
    ing, ger = services.get_user("ing@x"), services.get_user("ger@x")
    pv = services.preview(ing, {"from": "DIS206AA", "to": "DIS206BA"})
    assert any("Google Sheets" in w and "GOOGLE_ESCRIBIR" in w for w in pv["warnings"])
    o = services.create_order(ing, "codigo", {"from": "DIS206AA", "to": "DIS206BA"})
    r = services.approve(ger, o["id"])
    assert r["status"] == "parcial"                                       # lo local se hizo; la de Google queda para «Reintentar»
    res = services.get_order(ger, o["id"])["result"]
    assert [Path(d["file"]).name for d in res["done"]] == ["MDA100_L1V1R0_14-07-22.xlsx"]
    assert [Path(x["file"]).name for x in res["failed"]] == ["LDM-MDA100.gsheet"] and "GOOGLE_ESCRIBIR" in json.dumps(res["failed"], ensure_ascii=False)
    assert all(m == "GET" or "oauth2" in p or p == "/token" for m, p in goo.llamadas)


def test_el_indice_guardado_recuerda_las_planillas_de_google(cred, monkeypatch):
    engine, services, G, goo, docs, _ = cred
    monkeypatch.setenv("SCAN_TTL", "300")
    engine._scan_snap(docs, ttl=300)
    engine._SNAP.clear(); engine._SNAP_VIEJO.clear()
    viejo = engine._snapshot_de_disco(docs)
    assert viejo and any(engine.es_google(p) for p in viejo[1]) and viejo[3]["google"]
