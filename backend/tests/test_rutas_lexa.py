"""Lexa: rutas que se arman a mano, letras de otros alfabetos y datos de un recorrido anterior al ajuste de reglas."""
import subprocess
import json
from pathlib import Path

from app import agentes

RIM_ESP = r"Z:\Doc_Productos\SISTEMAS_CC\RC\RIM\Productos_Especiales\RIM3D1CBNA (RIM 48V 20A CS CB KBL12650) ICSSA"
RIT_CAT = r"Z:\Doc_Productos\SISTEMAS_CC\RC\RIT\Productos_Catalogo\RIT4M2MA"
RIT_ESP = r"Z:\Doc_Productos\SISTEMAS_CC\RC\RIT\Productos_Especiales\RIT4M2MA-1110 (RCTI 110 100 CD L)"
RIM_CAT = r"Z:\Doc_Productos\SISTEMAS_CC\RC\RIM\Productos_Catalogo\RIM4F1MA"
CONOCIDAS = [RIM_ESP, RIT_CAT, RIT_ESP, RIM_CAT]


def test_una_ruta_armada_en_el_contenedor_equivocado_se_corrige():
    mala = RIM_ESP.replace("Productos_Especiales", "Productos_Catalogo")
    texto, n = agentes.corregir_rutas(f"- {mala} — dos revisiones de la misma versión fuera de OBSOLETO", CONOCIDAS)
    assert n == 1
    assert texto == f"- {RIM_ESP} — dos revisiones de la misma versión fuera de OBSOLETO"


def test_una_ruta_correcta_o_desconocida_no_se_toca():
    ok = f"- {RIM_CAT} — dos archivos con la misma versión"
    assert agentes.corregir_rutas(ok, CONOCIDAS) == (ok, 0)
    ajena = r"- Z:\Otra\Cosa\CARPETA INVENTADA 123 — nada"
    assert agentes.corregir_rutas(ajena, CONOCIDAS) == (ajena, 0)
    sin_ruta = "RIM4F1MA tiene dos versiones"          # sin unidad no es una ruta: no se toca
    assert agentes.corregir_rutas(sin_ruta, CONOCIDAS) == (sin_ruta, 0)


def test_un_nombre_corto_dentro_de_otro_no_confunde_las_carpetas():
    texto = f"- {RIT_ESP} — sin versión"                  # contiene «RIT4M2MA» (otra carpeta) pero la que vale es la larga
    assert agentes.corregir_rutas(texto, CONOCIDAS) == (texto, 0)
    mala = RIT_ESP.replace("Productos_Especiales", "Productos_Catalogo")
    assert agentes.corregir_rutas(mala, CONOCIDAS) == (RIT_ESP, 1)


def test_un_nombre_repetido_en_dos_lugares_no_se_corrige():
    dos = CONOCIDAS + [RIM_ESP.replace("Productos_Especiales", "Otra")]
    mala = RIM_ESP.replace("Productos_Especiales", "Productos_Catalogo")
    assert agentes.corregir_rutas(mala, dos) == (mala, 0)    # ambiguo: se deja como vino


def test_se_sacan_las_letras_chinas_y_el_texto_normal_pasa_igual():
    assert agentes.sin_letras_ajenas("Todo esto es整理 de carpetas.") == "Todo esto es de carpetas."
    normal = "Acá va el panorama de la familia RC: 115 carpetas, 3 con problemas (ñandú, áéíóú)."
    assert agentes.sin_letras_ajenas(normal) == normal


def test_el_flujo_tambien_saca_las_letras_ajenas():
    js = Path(__file__).resolve().parents[2] / "n8n_agentes" / "generar.py"
    assert "sinLetrasAjenas" in js.read_text(encoding="utf-8")
    flujo = json.loads((Path(__file__).resolve().parents[2] / "workflows" / "servport-agentes.json").read_text(encoding="utf-8"))
    nodo = next(n for n in flujo["nodes"] if n["name"] == "Verificar salida")
    codigo = nodo["parameters"]["jsCode"]
    assert "sinLetrasAjenas(juntarFragmentos(" in codigo
    prueba = codigo.split("const intentar")[0].split("const sinLetrasAjenas")[0]
    fn = "const sinLetrasAjenas" + codigo.split("const sinLetrasAjenas", 1)[1].split("\n", 1)[0]
    r = subprocess.run(["node", "-e", fn + "\nconsole.log(sinLetrasAjenas('Todo esto es整理 de carpetas.'))"], capture_output=True, encoding="utf-8", errors="replace")
    assert r.stdout.strip() == "Todo esto es de carpetas.", r.stderr
    assert prueba is not None


def test_un_recorrido_anterior_al_ajuste_avisa_y_uno_nuevo_no():
    assert "datos_anteriores_al_ajuste_de_reglas" in agentes._datos_viejos({"actualizado": "2026-12-16T22:10:00"})
    assert agentes._datos_viejos({"actualizado": "2026-12-17T13:00:00"}) == {}
    assert agentes._datos_viejos({}) == {}                  # sin fecha (no hay datos): no se agrega nada


def test_la_lista_para_pegar_tiene_la_ruta_real_y_la_cantidad_exacta():
    r = {"hallazgos": [{"familia": "SISTEMAS_CC/RC/RIM", "producto": "A", "ruta": RIM_CAT, "detalle": "hay una dos revisiones de la misma versión fuera de OBSOLETO (L1V1R0, archivo local)"},
                       {"familia": "SISTEMAS_CC/RC/RIT", "producto": "B", "ruta": ""}]}
    out = agentes._lista_para_pegar(r)
    assert out["cantidad_exacta_de_carpetas_listadas"] == 2
    assert out["lista_para_pegar"].split("\n") == [f"- {RIM_CAT} — hay una dos revisiones de la misma versión fuera de OBSOLETO (L1V1R0, archivo local)", "- SISTEMAS_CC/RC/RIT/B"]
    assert agentes._lista_para_pegar({"hallazgos": []}) == {}


def test_los_prompts_piden_copiar_las_rutas_y_contar_bien():
    base = Path(__file__).resolve().parents[2] / "n8n_agentes" / "prompts"
    z = (base / "analista_z.md").read_text(encoding="utf-8")
    assert "lista_para_pegar" in z and "Productos_Catalogo" in z and "Solo español" in z
    lexa = (base / "lexa.md").read_text(encoding="utf-8")
    assert "letra por letra" in lexa and "tiene que ser igual a las líneas" in lexa


def test_la_regla_de_versiones_es_la_de_nico(tmp_path):
    """Conviven versiones y no importa el formato del nombre; solo se avisa de dos revisiones de la misma versión (o dos archivos idénticos en versión y revisión)."""
    from app import ldm
    def carpeta(nombre, archivos):
        d = tmp_path / nombre / "Listado de Materiales"
        d.mkdir(parents=True)
        for a in archivos:
            (d / a).write_bytes(b"")
        return tmp_path / nombre
    # versión vieja .ods al lado del Google Sheets nuevo (RIT4M2MA) y nombre sin LnVnRn (RIM2F1BMA): ningún aviso
    assert ldm.versiones_producto(carpeta("A", ["RIT4M2MA_L1V1R1_23-05-23.ods", "RIT4M2MA_L2V2R0_10-12-2025.gsheet - Acceso directo.lnk"]))[1] == []
    assert ldm.versiones_producto(carpeta("B", ["RIM2F1BMA_Ldm_V1_R1.ods"]))[1] == []
    # dos revisiones de la misma versión: aviso
    av = ldm.versiones_producto(carpeta("C", ["X_L1V1R1_01-01-25.ods", "X_L1V1R2_02-02-25.ods"]))[1]
    assert len(av) == 1 and "dos revisiones de la misma versión" in av[0]
    # mismo L, V y R en dos archivos: aviso aparte (posible copia)
    av = ldm.versiones_producto(carpeta("D", ["X_L1V1R1_01-01-25.ods", "X_L1V1R1_02-02-25.xlsx"]))[1]
    assert len(av) == 1 and "misma versión y revisión" in av[0]
    # L1V1 y L2V1 son listas distintas (otro número de lista): no se mezclan
    assert ldm.versiones_producto(carpeta("E", ["X_L1V1R1_01-01-25.ods", "X_L2V1R2_02-02-25.ods"]))[1] == []
