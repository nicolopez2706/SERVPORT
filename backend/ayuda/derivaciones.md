---
titulo: Derivar una consulta a una persona (Slack y mail)
claves: derivar, derivar a una persona, derivación, consultas derivadas, pasar la consulta, hablar con una persona, slack, correo, mail, área, no sabés, consultar a ingeniería, derivo una consulta, cómo derivo, cómo derivo una consulta, derivar una consulta, mandar una consulta a otra área, pasar la consulta a una persona, consultas derivadas
enlace: #/derivaciones
---
Cuando Lexa no puede resolver algo (o la consulta es de una persona, no de un sistema), ofrece **derivarla al área que corresponde** (Ingeniería, Abastecimiento, Administración, Gerencia, Sistemas o Producción). Aparecen botones «Derivar a [área] por Slack / por mail / por ambos»; también hay un botón fijo **«Derivar a una persona»** debajo del chat y la pantalla **Consultas derivadas** (en el menú de todas las áreas).

- **Nada sale hasta que la persona aprieta el botón.** Lexa solo sugiere el área y redacta la consulta.
- Queda registrado y auditado, y n8n avisa al área con «responder a» la persona que preguntó.
- Lexa no sugiere derivar a **tu propia área**.
- Los canales de Slack de cada área y los correos se configuran una vez (los correos no van al repositorio: están en `backend\data\derivaciones.json`). Si un área no tiene correo, sale solo por Slack; si no tiene ninguna vía, el portal no ofrece derivarle.
