import logging
from types import SimpleNamespace

import pytest
from flask import Flask
from flask_potion.exceptions import BackendConflict

from app.api.ecoe import before_update_ecoe
from app.model.ECOE import ChronoNotFound, ChronoTimeout, ECOEstatus


def _item(error):
    def delete_config():
        raise error

    return SimpleNamespace(id=4321, status=ECOEstatus.DRAFT, name="x", chrono_token="t", delete_config=delete_config)


@pytest.mark.parametrize("destino", [ECOEstatus.ARCHIVED, ECOEstatus.DRAFT])
@pytest.mark.parametrize("error,nivel", [
    (BackendConflict(err_chrono={"status_code": 409}), logging.WARNING),
    (ChronoTimeout(url="http://chrono"), logging.WARNING),
    (ChronoNotFound(url="http://chrono"), logging.INFO),
])
def test_fallo_de_borrado_se_registra_con_id(caplog, destino, error, nivel):
    flask_app = Flask(__name__)
    flask_app.logger.propagate = True
    with flask_app.app_context(), caplog.at_level(logging.INFO, logger=flask_app.logger.name):
        before_update_ecoe(None, _item(error), {"status": destino})

    registros = [r for r in caplog.records if "4321" in r.getMessage()]
    assert registros and registros[0].levelno == nivel
