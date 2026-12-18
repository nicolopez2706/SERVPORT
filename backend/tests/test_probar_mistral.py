"""probar_mistral.py: la prueba de la cuenta de Mistral antes de importar los flujos. Se simula la API (no sale a internet)."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import probar_mistral as P  # noqa: E402

CLAVE = "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE"


def _cuenta(ids, herramientas=True, lee=True):
    modelos = [{"id": i, "aliases": ["mistral-small-latest"] if i.startswith("mistral-small-4") else [], "capabilities": {"function_calling": True, "vision": True}} for i in ids]

    def llamar(clave, metodo, ruta, cuerpo=None, timeout=120):
        assert clave == CLAVE
        if ruta == "/models":
            return 200, {"data": modelos}
        if cuerpo.get("tools"):
            if not herramientas:
                return 200, {"choices": [{"message": {"content": "42"}}]}
            return 200, {"choices": [{"message": {"tool_calls": [{"function": {"name": "sumar", "arguments": json.dumps({"a": 17, "b": 25})}}]}}], "usage": {"total_tokens": 120}}
        texto = "RIT4H2MA" if lee else "no se lee"
        return 200, {"choices": [{"message": {"content": [{"type": "thinking", "thinking": []}, {"type": "text", "text": json.dumps({"atributos": [{"nombre": "codigo", "valor": texto}]})}]}}]}
    return llamar


def _g():
    return P._config()


def test_todo_en_orden(monkeypatch):
    g = _g()
    monkeypatch.setattr(P, "_llamar", _cuenta([g.GRANDE, "mistral-small-4-26-03"]))
    sal = []
    res = P.pruebas(CLAVE, g, salida=sal.append)
    assert res and all(ok for _, ok, _ in res), sal
    assert any("apunta a" in d for _, _, d in res)                    # el alias «latest» muestra a qué modelo real apunta
    assert CLAVE not in "\n".join(sal)                                 # la clave nunca se imprime


def test_modelo_que_la_cuenta_no_ve_se_avisa(monkeypatch):
    g = _g()
    monkeypatch.setattr(P, "_llamar", _cuenta(["otro-modelo"]))
    res = P.pruebas(CLAVE, g, salida=lambda *_: None)
    assert any(not ok and "no aparece en la lista" in d for _, ok, d in res)


def test_un_modelo_que_no_llama_herramientas_o_no_lee_falla(monkeypatch):
    g = _g()
    monkeypatch.setattr(P, "_llamar", _cuenta([g.GRANDE, "mistral-small-4-26-03"], herramientas=False))
    assert any(not ok and "usa herramientas" in n for n, ok, _ in P.pruebas(CLAVE, g, salida=lambda *_: None))
    monkeypatch.setattr(P, "_llamar", _cuenta([g.GRANDE, "mistral-small-4-26-03"], lee=False))
    assert any(not ok and "FOTO" in n for n, ok, _ in P.pruebas(CLAVE, g, salida=lambda *_: None))


def test_clave_invalida_corta_en_la_primera_prueba(monkeypatch):
    monkeypatch.setattr(P, "_llamar", lambda *a, **k: (401, {"message": "Unauthorized"}))
    res = P.pruebas(CLAVE, _g(), salida=lambda *_: None)
    assert len(res) == 1 and not res[0][1] and "401" in res[0][2]


def test_pdf_y_foto_de_prueba_son_validos():
    pdf = P._pdf_con_texto()
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    inicio = int(re.search(rb"startxref\n(\d+)\n", pdf).group(1))
    assert pdf[inicio:inicio + 4] == b"xref"                           # el índice del PDF apunta donde debe
    for n, m in enumerate(re.finditer(rb"(\d{10}) 00000 n", pdf), 1):
        assert pdf[int(m.group(1)):].startswith(b"%d 0 obj" % n)
    assert P._png_con_texto().startswith(b"\x89PNG")


def test_usa_los_modelos_reales_del_generador():
    g = _g()
    assert g.GRANDE.startswith("mistral-") and g.CHICO.startswith("mistral-") and 0 <= g.TEMPERATURA <= 0.3
