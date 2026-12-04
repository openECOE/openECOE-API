import logging
from types import SimpleNamespace

import pytest


def _error(nombre):
    from flask_potion.exceptions import BackendConflict

    from app.model.ECOE import ChronoNotFound, ChronoTimeout

    return {
        "BackendConflict": lambda: BackendConflict(err_chrono={"status_code": 409}),
        "ChronoTimeout": lambda: ChronoTimeout(url="http://chrono"),
        "ChronoNotFound": lambda: ChronoNotFound(url="http://chrono"),
    }[nombre]()


@pytest.mark.parametrize("destino", ["ARCHIVED", "DRAFT"])
@pytest.mark.parametrize("error,nivel", [
    ("BackendConflict", logging.WARNING),
    ("ChronoTimeout", logging.WARNING),
    ("ChronoNotFound", logging.INFO),
])
def test_fallo_de_borrado_se_registra_con_id(app, caplog, destino, error, nivel):
    from flask import current_app

    from app.api.ecoe import before_update_ecoe
    from app.model.ECOE import ECOEstatus

    excepcion = _error(error)

    def delete_config():
        raise excepcion

    item = SimpleNamespace(id=4321, status=ECOEstatus.DRAFT, name="x", chrono_token="t", delete_config=delete_config)

    with app.app_context():
        logger = current_app.logger
        logger.addHandler(caplog.handler)
        nivel_previo = logger.level
        logger.setLevel(logging.INFO)
        try:
            before_update_ecoe(None, item, {"status": getattr(ECOEstatus, destino)})
        finally:
            logger.removeHandler(caplog.handler)
            logger.setLevel(nivel_previo)

    registros = [r for r in caplog.records if "4321" in r.getMessage()]
    assert registros and registros[0].levelno == nivel
