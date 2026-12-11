"""Lectura segura de XML para los formatos de oficina (.ods, .xlsx, temas de color).

Los archivos .ods/.xlsx de las carpetas pueden venir de afuera (mails, pendrives, proveedores). Un XML malicioso podría traer una
declaración DOCTYPE/ENTITY para agotar la memoria («billion laughs») o leer archivos. Ningún documento de oficina legítimo la usa,
así que se rechaza antes de parsear. Solo biblioteca estándar: no hay nada que instalar."""
import io
# solo se usa después de rechazar DOCTYPE/ENTITY (ver _revisar)
import xml.etree.ElementTree as ET  # nosec B405


class XMLNoSeguro(ValueError):
    pass


def _revisar(datos):
    if isinstance(datos, str):
        datos = datos.encode("utf-8", "replace")
    if b"\x00" in datos[:8]:                                        # UTF-16/32: no es lo que escribe ninguna aplicación de oficina
        raise XMLNoSeguro("el XML usa una codificación no admitida")
    mayus = datos.upper()
    if b"<!DOCTYPE" in mayus or b"<!ENTITY" in mayus:
        raise XMLNoSeguro("el XML trae una declaración DOCTYPE/ENTITY, que no se admite")
    return datos


def fromstring(datos):
    return ET.fromstring(_revisar(datos))  # nosec B314


def iterparse(datos, events=("end",)):
    return ET.iterparse(io.BytesIO(_revisar(datos)), events=events)  # nosec B314
