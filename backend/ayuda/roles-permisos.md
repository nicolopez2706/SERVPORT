---
titulo: Roles y quién puede qué
claves: roles, permisos, supervisor, líder, quién puede, quien puede, aprobar, abastecimiento, ingeniería, gerencia, sistemas, administración, colaborador
enlace: #/pedidos
---
- **Abastecimiento**: mira códigos y planillas, avisa que falta un código, pide cambios, ve el pase a azul y el control contra Magnus.
- **Ingeniería**: pide cambios, genera códigos, aprueba pedidos y pases a azul, ejecuta la limpieza de obsoletos y el control contra Magnus.
- **Gerencia**: aprueba, rechaza y revierte; autoriza pases a azul; ve la auditoría.
- **Sistemas**: todo lo anterior, más usuarios, claves, accesos directos y estado del sistema.
- **Administración**: Cronos y Facturación. **Colaborador**: solo Cronos.
- **Facturación** la usan Administración, Abastecimiento, Gerencia y Sistemas. Cambiar nombres de archivos y los ajustes: Administración, Gerencia y Sistemas.
- **Dentro de Cronos** hay además permisos propios que no cambian el rol: el **líder** de un grupo y el **supervisor** de Ingeniería (ver el tema de Cronos). Ser supervisor no da permisos extra en el resto del portal.

Reglas fijas: nadie aprueba un pedido que pidió él mismo (salvo Sistemas); todo cambio guarda respaldo y se puede revertir; el usuario de automatización (n8n y agentes) **nunca** aprueba ni revierte.
