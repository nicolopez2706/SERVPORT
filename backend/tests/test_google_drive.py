"""Conexión con Google (cuenta de servicio) con un Google de mentira: lectura de colores, ruta -> id, edición verificada."""
import json
import urllib.parse

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app import google_drive as G
from app import ldm


@pytest.fixture()
def cred(tmp_path, monkeypatch):
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    f = tmp_path / "cuenta.json"
    f.write_text(json.dumps({"type": "service_account", "client_email": "servport@proyecto.iam.gserviceaccount.com", "private_key": pem}))
    monkeypatch.setenv("GOOGLE_CREDENCIALES", str(f))
    G._tok.update(valor="", vence=0)
    G._cache_ids.clear()
    return f


def _celda(t, rgb=None):
    c = {"formattedValue": t}
    if rgb:
        c["effectiveFormat"] = {"backgroundColor": dict(zip(("red", "green", "blue"), rgb))}
    return c


HOJA = [["Item", "Referencia", "Detalle", "Código Magnus", "Fabricante", "Proveedor", "Cantidad"],
        ["1", "", "Gabinete", "GABRCI4HMA", "", "", "1"],
        ["2", "", "Fuente", "FUE001XX", "", "", "2"],
        ["3", "", "Cable", "CAB999ZZ", "", "", "5"]]
COLORES = {2: (1, 1, 0), 3: (1, 0.75, 0)}                      # fila 3 amarilla, fila 4 naranja (FFC000)


class Google:
    def __init__(self):
        self.llamadas, self.valores = [], {"D3": "FUE001XX"}
        self.escrituras = []

    def __call__(self, metodo, url, cuerpo=None, cab=None):
        u = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(u.query)
        self.llamadas.append((metodo, u.path))
        if u.netloc == "oauth2.googleapis.com":
            return 200, json.dumps({"access_token": "tok", "expires_in": 3600}).encode()
        assert cab and cab["Authorization"] == "Bearer tok"
        if u.path == "/drive/v3/drives":
            return 200, json.dumps({"drives": [{"id": "D1", "name": "Doc_Productos"}]}).encode()
        if u.path == "/drive/v3/files":
            nombre = q["q"][0].split("'")[1]
            ids = {"04 - SISTEMAS_CC": "F1", "RIT4H2MA_L2V2R1": "ARCHIVO12345678901234567890"}
            return 200, json.dumps({"files": [{"id": ids[nombre], "name": nombre}] if nombre in ids else []}).encode()
        if u.path.endswith("/values:batchGet"):
            rangos = q["ranges"]
            return 200, json.dumps({"valueRanges": [{"values": [[self.valores.get(r.split("!")[1], "")]]} for r in rangos]}).encode()
        if u.path.endswith("/values:batchUpdate"):
            self.escrituras.append(json.loads(cuerpo))
            return 200, b"{}"
        if u.path.startswith("/v4/spreadsheets/"):
            filas = [{"values": [_celda(t, COLORES.get(i)) for t in fila]} for i, fila in enumerate(HOJA)]
            return 200, json.dumps({"properties": {"title": "RIT4H2MA_L2V2R1_07-07-2026"},
                                    "sheets": [{"properties": {"title": "Lista de materiales"}, "data": [{"rowData": filas}]}]}).encode()
        return 404, b"{}"


@pytest.fixture()
def goo(cred, monkeypatch):
    g = Google()
    monkeypatch.setattr(G, "_pedir_http", g)
    return g


def test_sin_credenciales_no_hay_google(monkeypatch):
    monkeypatch.delenv("GOOGLE_CREDENCIALES", raising=False)
    assert not G.configurado() and G.estado()["configurado"] is False and not G.escritura_habilitada()


def test_credenciales_que_no_son_de_cuenta_de_servicio(tmp_path, monkeypatch):
    f = tmp_path / "x.json"
    f.write_text('{"installed": {}}')
    monkeypatch.setenv("GOOGLE_CREDENCIALES", str(f))
    assert not G.configurado()


def test_estado_no_muestra_secretos(cred):
    e = G.estado()
    assert e["configurado"] and e["cuenta"].endswith("iam.gserviceaccount.com") and "private_key" not in json.dumps(e)


def test_lee_colores_de_google(goo):
    r = G.analizar("ARCHIVO12345678901234567890")
    assert (r["filas"], r["blanco"], r["amarillo"], r["naranja"]) == (3, 1, 1, 1)
    d = G.leer_filas("ARCHIVO12345678901234567890")
    assert [f["codigo"] for f in d["filas"]] == ["GABRCI4HMA", "FUE001XX", "CAB999ZZ"] and d["filas"][2]["color"] == "naranja"
    assert d["col_codigo"] == 3 and d["filas"][0]["fila"] == 2
    assert not goo.escrituras and all(m == "GET" or p.endswith("/token") for m, p in goo.llamadas)          # leer no escribe


def test_ruta_de_drive_para_escritorio_a_id(goo):
    ruta = r"G:\Unidades compartidas\Doc_Productos\04 - SISTEMAS_CC\RIT4H2MA_L2V2R1.gsheet"
    assert G.resolver(ruta) == "ARCHIVO12345678901234567890"
    assert G.resolver("https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit") == "1AbCdEfGhIjKlMnOpQrStUvWxYz"
    with pytest.raises(LookupError, match="unidad compartida"):
        G.id_desde_ruta(r"G:\Unidades compartidas\Otra\x.gsheet")


def test_gsheet_local_trae_el_id(tmp_path):
    p = tmp_path / "L.gsheet"
    p.write_text(json.dumps({"url": "https://docs.google.com/open?id=1AbCdEfGhIjKlMnOpQrStUvWxYz", "doc_id": "1AbCdEfGhIjKlMnOpQrStUvWxYz"}))
    assert G.resolver(str(p)) == "1AbCdEfGhIjKlMnOpQrStUvWxYz"


def test_edicion_apagada_por_defecto(goo):
    with pytest.raises(G.NoConfigurado):
        G.aplicar_cambios_codigos("A" * 25, [{"fila": 3, "codigo_actual": "FUE001XX", "codigo_nuevo": "FUE002XX"}])


def test_edicion_verifica_y_escribe(goo, monkeypatch):
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "1")
    hecho = G.aplicar_cambios_codigos("A" * 25, [{"fila": 3, "codigo_actual": "fue001xx", "codigo_nuevo": "FUE002XX"}])
    assert hecho == [{"celda": "D3", "antes": "fue001xx", "despues": "FUE002XX"}]
    assert goo.escrituras[0]["data"][0]["range"] == "'Lista de materiales'!D3" and goo.escrituras[0]["valueInputOption"] == "RAW"


def test_edicion_con_conflicto_no_toca_nada(goo, monkeypatch):
    monkeypatch.setenv("GOOGLE_ESCRIBIR", "1")
    goo.valores["D3"] = "OTRO999"                                    # alguien la cambió mientras tanto
    with pytest.raises(G.ConflictoEdicion):
        G.aplicar_cambios_codigos("A" * 25, [{"fila": 3, "codigo_actual": "FUE001XX", "codigo_nuevo": "FUE002XX"}])
    assert not goo.escrituras


def test_el_escaner_lee_la_version_de_google(goo, tmp_path, monkeypatch):
    p = tmp_path / "Doc" / "RC" / "Productos_Catalogo" / "RIT4H2MA 110"
    (p / "02 - Listado de Materiales").mkdir(parents=True)
    (p / "02 - Listado de Materiales" / "RIT4H2MA_L2V2R1_07-07-2026.gsheet - Acceso directo.lnk").write_bytes(b"x")
    monkeypatch.setattr(G, "resolver", lambda dato: "ARCHIVO12345678901234567890")
    prods, _ = ldm._productos(tmp_path / "Doc")
    f = ldm.escanear_producto(*prods[0])
    assert f["estado"] == "leida" and f["pase"] == "bloquea" and f["naranja"] == 1 and f["google_id"] == "ARCHIVO12345678901234567890"
    assert ldm.leer_filas_de(f)["filas"][0]["codigo"] == "GABRCI4HMA"


def test_si_google_falla_se_dice_y_no_se_inventa(cred, tmp_path, monkeypatch):
    p = tmp_path / "Doc" / "RC" / "Productos_Catalogo" / "RIT4H2MA 110" / "02 - Listado de Materiales"
    p.mkdir(parents=True)
    (p / "RIT4H2MA_L2V2R1_x.gsheet - Acceso directo.lnk").write_bytes(b"x")
    monkeypatch.setattr(G, "resolver", lambda dato: "ARCHIVO12345678901234567890")
    monkeypatch.setattr(G, "_pedir_http", lambda metodo, url, *a, **k: (200, b'{"access_token":"t","expires_in":3600}') if "oauth2" in url else (403, b'{"error": {"message": "sin permiso"}}'))
    prods, _ = ldm._productos(tmp_path / "Doc")
    f = ldm.escanear_producto(*prods[0])
    assert f["estado"] == "google_sin_acceso" and f["pase"] == "" and "sin permiso" in f["detalle"]


def test_auditor_de_accesos(goo, tmp_path, monkeypatch):
    import auditar_accesos_google as A
    z = tmp_path / "Doc"
    (z / "P1" / "OBSOLETO").mkdir(parents=True)
    (z / "P1" / "a_L1V1R1.gsheet - Acceso directo.lnk").write_bytes(b"x")
    (z / "P1" / "OBSOLETO" / "viejo.lnk").write_bytes(b"x")            # dentro de OBSOLETO no se mira
    (z / "P2").mkdir()
    (z / "P2" / "roto.lnk").write_bytes(b"x")
    monkeypatch.setattr(G, "resolver", lambda d: "ARCHIVO12345678901234567890")
    monkeypatch.setattr(G, "permisos", lambda i: {"nombre": "x", "tipo": "", "lectura": True, "edicion": True})
    filas = A.revisar(z)
    assert len(filas) == 2
    g = next(f for f in filas if f["tipo"] == "google")
    assert (g["lectura"], g["edicion"]) == ("sí", "sí")
    assert next(f for f in filas if f["tipo"] == "roto")["detalle"]
    monkeypatch.setattr(G, "permisos", lambda i: (_ for _ in ()).throw(PermissionError("Google rechazó el acceso")))
    g = next(f for f in A.revisar(z) if f["tipo"] == "google")
    assert g["lectura"] == "no" and "rechazó" in g["detalle"]
