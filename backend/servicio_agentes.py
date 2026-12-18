"""Crea (o muestra) las identidades de los AGENTES de n8n: una por agente, cada una con sus permisos mínimos, y entrega un token por agente.

Cada agente usa SU token en n8n (una credencial por agente). Así, si uno se compromete o se equivoca, se apaga solo ese, al instante,
sin tocar a los demás. Los agentes solo leen y proponen: nunca aprueban ni escriben en Magnus.

Uso (desde la carpeta backend, con el entorno virtual activado):
    python servicio_agentes.py                      crea los agentes que falten y muestra un token nuevo para cada uno
    python servicio_agentes.py --agente corrector_ldm   solo ese agente
    python servicio_agentes.py --dias 90            token con otra duración (por defecto 90 días: renovarlos es parte del cuidado)
    python servicio_agentes.py --listar             muestra agentes, permisos y último uso (sin tokens)
    python servicio_agentes.py --apagar corrector_ldm    lo apaga YA (su token deja de servir aunque no haya vencido)
    python servicio_agentes.py --prender corrector_ldm
Los tokens se muestran UNA vez en esta pantalla: copiarlos directo a la credencial de n8n y no guardarlos en ningún otro lado."""
import argparse
import json

from app import agentes
from app.db import connect, init_db
from app.security import make_token


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agente")
    ap.add_argument("--dias", type=int, default=90)
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--apagar")
    ap.add_argument("--prender")
    a = ap.parse_args()
    init_db()
    con = connect()
    try:
        if a.apagar or a.prender:
            n = a.apagar or a.prender
            if n not in agentes.AGENTES:
                raise SystemExit(f"No existe el agente «{n}». Opciones: {', '.join(agentes.AGENTES)}")
            con.execute("UPDATE agentes SET activo=? WHERE nombre=?", (0 if a.apagar else 1, n))
            con.commit()
            print(f"Agente {n}: {'APAGADO' if a.apagar else 'prendido'}.")
            return
        if a.listar:
            for r in con.execute("SELECT * FROM agentes ORDER BY nombre"):
                print(f"{r['nombre']:<16} {'activo' if r['activo'] else 'APAGADO':<8} permisos: {', '.join(json.loads(r['scopes']))}  último uso: {r['ultimo_uso'] or '—'}")
            return
        nombres = [a.agente] if a.agente else list(agentes.AGENTES)
        for n in nombres:
            if n not in agentes.AGENTES:
                raise SystemExit(f"No existe el agente «{n}». Opciones: {', '.join(agentes.AGENTES)}")
        salida = []
        for n in nombres:
            scopes = agentes.AGENTES[n][1]
            mail = agentes.registrar(con, n)
            salida.append((n, scopes, make_token(mail, hours=24 * a.dias)))
        con.commit()
    finally:
        con.close()
    for n, scopes, tok in salida:
        print(f"\n=== {n}  (permisos: {', '.join(scopes)}) — token válido {a.dias} días ===\n{tok}")
    print("\nEn n8n: credencial «Header Auth» con nombre Authorization y valor  Bearer <token>  (una credencial por agente).")


if __name__ == "__main__":
    main()
