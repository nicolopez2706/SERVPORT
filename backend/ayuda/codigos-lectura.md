---
titulo: Cómo leer un código de producto (familias y formatos)
claves: leer un código, se lee el código, cómo se lee, lectura de códigos, leer códigos, interpretar un código, qué significa el código, formato del código, partes del código, rit, rat, rim, ram, rdt, rdm, set, bb, banco, inversor, einv, ser, serp, eh, hospitalario, trafo, tat, tam, tmm, tms, nucleo, prensayugo, choque, mcd, mda, mrc, tensión, corriente, cadenas, versión, revisión, instructivo, i.fp02
enlace: #/armar
---
Un código de producto de SERVELEC se compone de **partes** que dicen qué es y cómo es, según el **instructivo de codificación** de su familia (I.FP02.xx de Ingeniería de Producto). En los formatos de abajo, **X es una letra, Φ es un número** y lo que va entre corchetes es opcional. Al final siempre hay **versión y revisión** (letras; la **última letra del código es la revisión**: «A» en los productos nuevos).

| Familia | Qué es | Instructivo | Formato (partes en orden) |
|---|---|---|---|
| RC | Cargadores RC | I.FP02.01 | XXX Φ X Φ [B] X X [-ΦΦΦΦ] · modelo, tensión, corriente, cadenas, [baterías], versión, revisión, [-IP, comunicación, MPL, alarmas] |
| RD | Cargadores RD | I.FP02.03 | XXX Φ X Φ X X [-ΦΦΦ] |
| SET | Cargadores SET | I.FP02.06 | SET Φ X Φ R Φ X X X · tensión, corriente, cadenas, R + módulos, corriente por módulo, versión, revisión |
| BB | Bancos de baterías | I.FP02.05 | BB X X ΦΦΦ _ ΦΦΦ _ X X · tipo de banco, batería, Ah, cantidad, versión, revisión |
| EINV / INV | Equipos inversores (rack 19") / Inversores CC-CA | I.FP02.07 | EINV: E Φ U + código de inversor · INV: XXX X Φ Φ[Φ] X X |
| SER / SERP | Sistemas de Energía de Reserva | I.FP02.09 | SER[P] Φ X Φ X Φ X X X · datos del SET y del inversor |
| EH | Equipos hospitalarios | I.FP02.10 | EH Φ Φ Φ _ ΦΦ [ΦΦ] X X Φ X X · tipo, potencia, monitor, aisladas, opcionales, versión, revisión |
| TRAFO | Transformadores | I.FP02.08 | MODELO + potencia en kVA (la K hace de coma) + n.º cronológico de 3 cifras + versión + revisión (ej. TAT100K001AA) |
| NUCLEO / PY | Núcleos / Prensayugos | I.FP02.08 | NUCLEO: X ΦΦΦ ΦΦΦ ΦΦΦ ΦΦΦ X Φ · PY: PY X ΦΦΦ ΦΦΦ X Φ X X |
| TR_RC, CH, MCD, MDA, MRC | Transformadores rectificadores, choques y módulos de cargadores RC | I.FP02.02 | TRT/TRM + tensión + corriente; CH + inductancia + corriente; MCD, MDA y MRC + tensión/corriente y tipo |

**Ejemplo real:** RIT4H2MA = RIT (cargador RC inteligente trifásico) · 4 (110 Vcc) · H (50 A) · 2 (cadena doble) · M (versión) · A (revisión). Para el detalle exacto de cada parte, Lexa usa la herramienta de lectura de códigos del portal, que aplica las tablas oficiales; no se infieren partes por parecido.

**Familias sin instructivo cargado** (UPS, conversores, filtros de armónicos, RG, RGSC y varias subfamilias de transformadores): no se arma ni se interpreta ningún código; las reglas las define Ingeniería (Luca).
