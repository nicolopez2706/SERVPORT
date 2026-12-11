---
titulo: Cómo funciona un pedido de cambio de código
claves: pedido, cambio de código, reemplazo, aprobar, aprobación, rechazar, revertir, respaldo, ejecutar, asistente
enlace: #/pedidos
---
Un **pedido** es una solicitud de cambiar un código por otro en las planillas (o de agregar reemplazos posibles).

1. **Se pide**: desde *Cambiar un código* o escribiéndole al Asistente («cambiar DIS206AA por DIS206BA»). El portal simula primero y muestra qué celdas y archivos tocaría.
2. **Se aprueba**: lo aprueba **otra persona** de Ingeniería, Gerencia o Sistemas (nadie aprueba lo que pidió él mismo, salvo Sistemas).
3. **Se ejecuta**: el portal guarda un **respaldo** de cada archivo y cambia solo lo aprobado. Si una planilla está abierta por otra persona o tiene contenido que no se puede conservar, no la toca y lo avisa.
4. **Se puede revertir** (Gerencia y Sistemas): cada archivo vuelve a su estado anterior desde el respaldo.

El Asistente arma el pedido pero **nunca** aprueba, rechaza, revierte ni limpia: eso lo decide una persona desde *Pedidos*. Con `READ_ONLY=1` el portal simula y pide, pero no aplica nada.
