"""Sugerencia de código a partir de la descripción, con las reglas de los instructivos: solo arma el código cuando la descripción trae TODOS los datos."""
import pytest

from app import codificacion as cod
from app import sugerir_codigo as sg


@pytest.mark.parametrize("detalle,esperado", [
    ("Cargador RC inteligente trifásico 110 Vcc 50 A doble cadena gabinete liviano", "RIT4H2MA"),     # RIT4H2MA-0110 del instructivo, sin sufijo
    ("Cargador RC analógico monofásico 24V 20A cadena simple gabinete pesado", "RAM2D1AA"),
    ("Cargador RD digital trifásico 110V 50A doble cadena gabinete liviano", "RDT4H2MA"),
    ("Banco de baterías escalonado 92 baterías KPL 100Ah", "BBEA100_92_AA"),                          # ejemplo del instructivo
    ("Banco de baterías vertical con bandeja antiderrame 55 baterías KPM 150 Ah", "BBVB150_55_BA"),
    ("Choque 1,3mH 40A", "CH01M3040AAA"),
    ("Choque 0,47 mH 160 A", "CH0M47160AAA"),
    ("Módulo diodo de acople 100A semifondo", "MDA100ASFAA"),
    ("Módulo rectificador totalmente controlado trifásico 100A", "MRC100ATTAA"),
    ("Inversor monofásico 220 Vca 110 Vcc 3 kVA RS485", "INMB43BA"),
])
def test_arma_el_codigo_cuando_la_descripcion_trae_todo(detalle, esperado):
    r = sg.sugerir(detalle)
    assert r["codigo"] == esperado and not r["falta"]
    assert cod.leer(r["codigo"])["valido"]                    # siempre pasa por las reglas del instructivo


@pytest.mark.parametrize("detalle", [
    "Cargador RC inteligente trifásico 110V 50A doble cadena",          # no dice si el gabinete es liviano o pesado
    "Cargador RC trifásico 110V 50A doble cadena liviano",              # no dice si es inteligente o analógico
    "Choque RCM 110-10 - 40mHy",                                        # no dice la corriente
    "Banco de baterías escalonado KPL 100Ah",                           # no dice cuántas baterías
    "Inversor monofásico 220 Vca 3 kVA RS485",                          # no dice la tensión de entrada
])
def test_si_falta_un_dato_no_inventa_el_codigo_y_dice_cual_falta(detalle):
    r = sg.sugerir(detalle)
    assert r["codigo"] == "" and r["falta"] and r["familia"]


def test_transformador_toma_el_cronologico_de_magnus():
    ex = {"TAT100K001AA", "TAT100K004BA", "TAT100K999AA"}
    assert sg.sugerir("Transformador seco de aislación trifásico 100 kVA", ex)["codigo"] == "TAT100K005AA"       # 999 es genérico: no cuenta
    assert sg.sugerir("Transformador de aislación monofásico 500VA", set())["codigo"] == "TAM0K5001AA"
    sin = sg.sugerir("Transformador seco de aislación trifásico 100 kVA")                                         # sin Magnus a mano no inventa el cronológico
    assert sin["codigo"] == "" and "cronológico" in " ".join(sin["falta"])
    assert sg.sugerir("Transformador seco de aislación trifásico 700 kVA", ex)["codigo"] == ""                    # máximo de diseño 650 kVA


def test_avisa_si_el_codigo_ya_existe():
    r = sg.sugerir("Choque 1,3mH 40A", {"CH01M3040AAA"})
    assert r["codigo"] == "CH01M3040AAA" and r["existe"]


def test_lo_que_no_tiene_instructivo_no_recibe_un_codigo_inventado():
    for d in ("Relé de tensión monofásico para protección RUM 3M BAW", "Pulsador 15mm ACE 1NA verde", "Transformador de corriente 100/5",
              "PdS V1 (Falta definir Valores de Resistencia y Capacidad)", "", "K5"):
        r = sg.sugerir(d)
        assert r["codigo"] == "" and r["como"]
    r = sg.sugerir("Placa de Fuente", {"PMT_PDFBA", "PMT_X1", "OTRO"})
    assert r["codigo"] == "" and "PMT_" in r["como"] and r["vecinos"] == ["PMT_PDFBA", "PMT_X1"]


def test_aviso_si_el_codigo_propuesto_es_de_otra_familia():
    assert "BB" in sg.aviso_familia("RIT4H2MA", "Banco de baterías escalonado 92 KPL 100Ah")
    assert sg.aviso_familia("BBEA100_92_AA", "Banco de baterías escalonado 92 KPL 100Ah") == ""
    assert sg.aviso_familia("", "lo que sea") == ""
    assert "no cumple" in sg.aviso_familia("RIT9ZZ", "Cargador RC trifásico") or sg.aviso_familia("RIT9ZZ", "Cargador RC trifásico") != ""
