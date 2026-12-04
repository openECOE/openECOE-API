"""Firma de las llamadas de la API al cronómetro (cabecera ``X-Chrono-Key``).

La firma es ``HMAC-SHA256(SECRET_KEY, método + \\n + ruta + \\n + cuerpo)`` en hexadecimal. La calculan la API (al
llamar) y el cronómetro (al verificar), por eso vive aquí, en un módulo compartido.
"""
import hashlib
import hmac
from urllib.parse import urlparse

CHRONO_KEY_HEADER = "X-Chrono-Key"


def _to_bytes(value):
    if value is None:
        return b""
    if isinstance(value, str):
        return value.encode("utf-8")
    return bytes(value)


def sign_request(secret, method, path, body=b""):
    """Firma (hexadecimal) de una petición. ``path`` es solo el path (``/load``, ``/start/12``)."""
    # Con separadores, para que ``/start/1`` + cuerpo ``2`` no firme igual que ``/start/12``.
    message = _to_bytes(method.upper()) + b"\n" + _to_bytes(path) + b"\n" + _to_bytes(body)
    return hmac.new(_to_bytes(secret), message, hashlib.sha256).hexdigest()


def path_of(url):
    """Path de una URL completa (``http://chrono:5001/start/12`` -> ``/start/12``)."""
    return urlparse(url).path


def signed_headers(secret, method, url, body=b"", headers=None):
    """Cabeceras con la firma de la petición ``method url`` con ese cuerpo (bytes exactos que se envían)."""
    result = dict(headers or {})
    result[CHRONO_KEY_HEADER] = sign_request(secret, method, path_of(url), body)
    return result
