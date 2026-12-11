"""Prueba la conexión con Google (cuenta de servicio). No modifica nada. Uso (PowerShell COMÚN, dentro de backend):  python probar_google.py
Dice: si encontró las credenciales, con qué cuenta entra, qué unidades compartidas ve y si la edición está habilitada."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import google_drive as G  # noqa: E402

e = G.estado()
if not e["configurado"]:
    print("✗ Sin conexión:", e["motivo"])
    print("  Guía: docs/GOOGLE_CUENTA_SERVICIO.md")
    sys.exit(2)
print("✓ Credenciales leídas. La cuenta de servicio es:", e["cuenta"])
try:
    r = G.probar()
except Exception as ex:
    print("✗ Google no dio acceso:", ex)
    print("  Revisá que estén habilitadas las APIs «Google Drive» y «Google Sheets» en el proyecto de Google Cloud.")
    sys.exit(3)
if r["unidades_compartidas"]:
    print("✓ Unidades compartidas que ve:", ", ".join(r["unidades_compartidas"]))
else:
    print("! Entra a Google pero NO ve ninguna unidad compartida: falta agregar la cuenta como miembro de «Doc_Productos» (paso 6 de la guía).")
print("Edición:", "HABILITADA (GOOGLE_ESCRIBIR=1; solo se usa tras aprobar una propuesta)" if e["escritura"] else "apagada (solo lectura)")
