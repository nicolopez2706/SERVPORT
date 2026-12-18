"""Adaptador de la API de Magnus (Softech). TODO LO QUE ESCRIBE EN MAGNUS ESTÁ APAGADO POR DEFECTO.

Hoy el portal solo LEE Magnus (planilla o SQL de solo lectura). Cuando Softech entregue el acceso a la API, este es el único lugar
donde se completa la conexión. Para que algo se escriba tienen que cumplirse TODAS estas condiciones:
  1. Están completos MAGNUS_API_URL y la credencial (MAGNUS_API_TOKEN, en el .env: nunca en el código ni en documentos).
  2. MAGNUS_API_ESCRIBIR=1 (lo prende una persona, a propósito).
  3. Una persona autorizó la acción en el portal (pase a azul autorizado / propuesta de alta aprobada). Los agentes de n8n no escriben nunca
     por su cuenta: solo proponen.
  4. La API respondió que la operación existe y se completó (el portal no da nada por hecho: relee Magnus y marca «aplicada» recién cuando ve el cambio).

Qué falta saber de Softech (completar cuando lo entreguen): dirección y forma de autenticación, cómo se lista un pedido por estado, qué operación
cambia el estado de verde a azul, qué operación da de alta un artículo (campos obligatorios), y si hay un entorno de prueba. Mientras tanto
las funciones de escritura lanzan NoConfigurado y el pase sigue siendo manual."""
import os


class NoConfigurado(RuntimeError):
    """La escritura en Magnus no está habilitada o falta completar la conexión."""


def _env(k):
    return os.getenv(k, "").strip()


def escritura_habilitada():
    return bool(_env("MAGNUS_API_URL") and _env("MAGNUS_API_TOKEN") and _env("MAGNUS_API_ESCRIBIR").lower() in ("1", "true", "si", "sí", "on"))


def estado():
    """Para la pantalla de estado: qué está listo y qué falta (sin mostrar valores)."""
    return {"url": bool(_env("MAGNUS_API_URL")), "credencial": bool(_env("MAGNUS_API_TOKEN")),
            "escribir": _env("MAGNUS_API_ESCRIBIR").lower() in ("1", "true", "si", "sí", "on"), "habilitada": escritura_habilitada()}


def pasar_a_azul(interno):
    """Cambia el pedido de verde a azul en Magnus. PENDIENTE de la documentación de la API de Softech."""
    if not escritura_habilitada():
        raise NoConfigurado("La escritura en Magnus no está habilitada: pasá el pedido a azul a mano en Magnus.")
    raise NoConfigurado("Falta completar magnus_api.pasar_a_azul con la operación de la API de Softech (todavía no se entregó su documentación).")


def alta_articulo(datos):
    """Da de alta un artículo en Magnus. PENDIENTE de la documentación de la API de Softech."""
    if not escritura_habilitada():
        raise NoConfigurado("La escritura en Magnus no está habilitada: el alta se hace a mano en Magnus.")
    raise NoConfigurado("Falta completar magnus_api.alta_articulo con la operación de la API de Softech (todavía no se entregó su documentación).")
