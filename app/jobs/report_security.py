"""Seguridad del render de informes PDF.

Las plantillas de informe las edita un usuario, así que WeasyPrint no puede seguir cualquier URL (``file://``, servidores internos…)
y Jinja no puede dar acceso a los internos de Python. Norma (ADR 0001): las plantillas solo usan imágenes incrustadas (``data:``);
los recursos de red están bloqueados salvo los hosts ``https`` de ``OPENECOE_REPORT_ALLOWED_HOSTS``.
"""
import logging
import os
from urllib.parse import urlsplit

from jinja2.sandbox import SandboxedEnvironment

log = logging.getLogger(__name__)

ALLOWED_HOSTS_ENV = "OPENECOE_REPORT_ALLOWED_HOSTS"


def allowed_hosts() -> frozenset:
    """Hosts ``https`` permitidos (lista separada por comas en la variable de entorno; vacía por defecto)."""
    raw = os.environ.get(ALLOWED_HOSTS_ENV, "")
    return frozenset(host.strip().lower() for host in raw.split(",") if host.strip())


def is_url_allowed(url: str, hosts) -> bool:
    """``data:`` siempre; ``https`` solo a los `hosts` indicados (sin credenciales en la URL y solo en el puerto 443)."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme == "data":
        return True
    try:
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return False
    return scheme == "https" and parts.username is None and port in (None, 443) and host in hosts


def _block(url: str):
    log.warning("Informe: recurso bloqueado en la plantilla (solo se permiten imágenes data: y hosts https de %s): %s",
                ALLOWED_HOSTS_ENV, url[:200])
    raise ValueError("Recurso bloqueado en la plantilla de informe")


def report_url_fetcher(hosts=None):
    """``url_fetcher`` de WeasyPrint: solo ``data:`` y ``https`` a los hosts permitidos (por defecto, los de la variable de entorno).

    Un recurso bloqueado lanza ``ValueError``: WeasyPrint lo omite y sigue generando el PDF; aquí se registra el aviso.
    WeasyPrint se importa aquí y no al cargar el módulo porque necesita Pango.
    """
    hosts = allowed_hosts() if hosts is None else frozenset(h.lower() for h in hosts)

    try:
        from weasyprint.urls import URLFetcher
    except ImportError:
        # Falla cerrado: sin URLFetcher (que permite desactivar redirecciones) solo se admiten imágenes data:.
        from weasyprint import default_url_fetcher

        def fetcher(url, *args, **kwargs):
            if not is_url_allowed(url, frozenset()):
                _block(url)
            return default_url_fetcher(url, *args, **kwargs)

        return fetcher

    class ReportUrlFetcher(URLFetcher):
        def fetch(self, url, headers=None):
            if not is_url_allowed(url, hosts):
                _block(url)
            return super().fetch(url, headers)

    # Sin redirecciones: un host permitido no puede reenviar a uno interno.
    return ReportUrlFetcher(allowed_protocols={"data", "https"}, allow_redirects=False)


def template_environment() -> SandboxedEnvironment:
    """Entorno Jinja en sandbox y con autoescape de HTML."""
    return SandboxedEnvironment(autoescape=True)
