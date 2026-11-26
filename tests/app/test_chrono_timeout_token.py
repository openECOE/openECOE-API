from datetime import datetime, timedelta

import pytest
import requests



def _user_with_token(expiration):
    from app.model import db
    from app.model.User import User

    user = User.query.filter_by(email="admin@openecoe.es").first()
    user.token = "token-prueba-f2"
    user.token_expiration = expiration
    db.session.commit()
    return user


def _db():
    from app.model import db

    return db


def test_check_token_no_escribe_si_queda_mas_de_la_mitad():
    expiration = (datetime.utcnow() + timedelta(seconds=70000)).replace(microsecond=0)
    _user_with_token(expiration)

    from app.model.User import User

    user = User.check_token("token-prueba-f2", expires_in=86400)

    assert user is not None
    assert user.token_expiration == expiration


def test_check_token_prolonga_si_queda_menos_de_la_mitad():
    from app.model.User import User

    _user_with_token(datetime.utcnow() + timedelta(seconds=1000))

    user = User.check_token("token-prueba-f2", expires_in=86400)

    assert user is not None
    assert user.token_expiration > datetime.utcnow() + timedelta(seconds=80000)
    # La escritura ya está confirmada: no queda transacción pendiente.
    assert not _db().session.dirty


def test_check_token_caducado_o_inexistente_devuelve_none():
    from app.model.User import User

    _user_with_token(datetime.utcnow() - timedelta(seconds=5))

    assert User.check_token("token-prueba-f2") is None
    assert User.check_token("no-existe") is None


@pytest.mark.parametrize(
    "error, expected",
    [
        (requests.exceptions.ReadTimeout, "ChronoTimeout"),
        (requests.exceptions.ConnectTimeout, "ChronoTimeout"),
        (requests.exceptions.ConnectionError, "ChronoNotFound"),
    ],
)
def test_llamadas_al_cronometro_convierten_errores(monkeypatch, error, expected):
    from app.model.ECOE import ChronoNotFound, ChronoTimeout

    expected = {"ChronoTimeout": ChronoTimeout, "ChronoNotFound": ChronoNotFound}[expected]
    from app.model.ECOE import ECOE

    seen = {}

    def fake(*args, **kwargs):
        seen["timeout"] = kwargs.get("timeout")
        raise error()

    for name in ("post", "get", "delete"):
        monkeypatch.setattr(requests, name, fake)

    ecoe = ECOE.query.first()
    ecoe.chrono_token = "t"
    for call in (ecoe.start, ecoe.chrono_status, ecoe.delete_config,
                 lambda: ecoe.loop(True), ecoe.load_config):
        with pytest.raises(expected):
            call()
        assert seen["timeout"] == (3, 10)


def test_chrono_timeout_es_504_con_mensaje_claro():
    from app.model.ECOE import ChronoTimeout

    exc = ChronoTimeout(url="http://x")
    assert exc.status_code == 504
    assert "no responde" in exc.as_dict()["message"]
