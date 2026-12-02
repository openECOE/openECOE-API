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


def test_check_token_revocado_entre_select_y_update_no_se_reactiva(monkeypatch):
    """Si el logout se confirma tras el SELECT, el UPDATE no prolonga el token."""
    from app.model import db
    from app.model.User import User

    _user_with_token(datetime.utcnow() + timedelta(seconds=1000))
    real_filter = type(User.query).filter
    state = {"done": False}

    def filter_y_revoca(self, *args, **kwargs):
        # Primer filter() con condiciones del UPDATE (más de un criterio): simula el logout.
        if len(args) > 1 and not state["done"]:
            state["done"] = True
            db.session.execute(
                db.update(User)
                .where(User.token == "token-prueba-f2")
                .values(token_expiration=datetime.utcnow() - timedelta(seconds=1))
            )
        return real_filter(self, *args, **kwargs)

    monkeypatch.setattr(type(User.query), "filter", filter_y_revoca)
    assert User.check_token("token-prueba-f2", expires_in=86400) is None
    assert state["done"]
    monkeypatch.undo()
    stored = db.session.execute(
        db.select(User.token_expiration).where(User.token == "token-prueba-f2")
    ).scalar()
    assert stored < datetime.utcnow()


def test_check_token_con_mas_de_la_mitad_no_ejecuta_update():
    from sqlalchemy import event

    from app.model import db
    from app.model.User import User

    _user_with_token(datetime.utcnow() + timedelta(seconds=70000))
    sentencias = []

    def registra(conn, cursor, statement, *args):
        sentencias.append(statement.strip().upper())

    event.listen(db.engine, "before_cursor_execute", registra)
    try:
        assert User.check_token("token-prueba-f2", expires_in=86400) is not None
    finally:
        event.remove(db.engine, "before_cursor_execute", registra)

    assert sentencias, "debería haberse ejecutado al menos el SELECT"
    assert not [s for s in sentencias if s.startswith(("UPDATE", "INSERT", "DELETE"))]


def test_check_token_con_menos_de_la_mitad_ejecuta_un_update():
    from sqlalchemy import event

    from app.model import db
    from app.model.User import User

    _user_with_token(datetime.utcnow() + timedelta(seconds=1000))
    sentencias = []

    def registra(conn, cursor, statement, *args):
        sentencias.append(statement.strip().upper())

    event.listen(db.engine, "before_cursor_execute", registra)
    try:
        User.check_token("token-prueba-f2", expires_in=86400)
    finally:
        event.remove(db.engine, "before_cursor_execute", registra)

    assert len([s for s in sentencias if s.startswith("UPDATE")]) == 1


@pytest.fixture
def cronometro_no_responde(monkeypatch):
    def lento(*args, **kwargs):
        raise requests.exceptions.ReadTimeout()

    for name in ("post", "get", "delete"):
        monkeypatch.setattr(requests, name, lento)


def _ecoe_con_ronda(estado):
    from app.model import db
    from app.model.ECOE import ECOE, ECOEstatus
    from app.model.Round import Round

    ecoe = ECOE.query.filter_by(name="Test ECOE 2").first()
    ecoe.status = ECOEstatus(estado)
    ecoe.chrono_token = "t"
    if not ecoe.rounds:
        db.session.add(Round(id_ecoe=ecoe.id, round_code="R1", description="R1"))
    db.session.commit()
    return ecoe.id


def _estado(ecoe_id):
    from app.model import db
    from app.model.ECOE import ECOE

    db.session.expire_all()
    return ECOE.query.get(ecoe_id).status.value


@pytest.mark.parametrize(
    "accion, estado_inicial, estado_final",
    [("publish", "DRAFT", "PUBLISHED"), ("draft", "PUBLISHED", "DRAFT")],
)
def test_publish_y_draft_con_timeout_continuan(
    app, test_with_admin_user, cronometro_no_responde, accion, estado_inicial, estado_final
):
    ecoe_id = _ecoe_con_ronda(estado_inicial)

    resp = app.test_client().post("/backend/api/v1/ecoes/%d/%s" % (ecoe_id, accion))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _estado(ecoe_id) == estado_final


@pytest.mark.parametrize("ronda", ["RUNNING", "PAUSED"])
def test_draft_con_cronometro_accesible_y_ronda_activa_devuelve_409(
    app, test_with_admin_user, monkeypatch, ronda
):
    from app.model.ECOE import ECOE

    ecoe_id = _ecoe_con_ronda("PUBLISHED")
    monkeypatch.setattr(ECOE, "chrono_status", lambda self: {"1": ronda})

    resp = app.test_client().post("/backend/api/v1/ecoes/%d/draft" % ecoe_id)

    assert resp.status_code == 409, resp.get_data(as_text=True)
    assert _estado(ecoe_id) == "PUBLISHED"


def test_start_con_timeout_devuelve_504_por_http(app, test_with_admin_user, cronometro_no_responde):
    ecoe_id = _ecoe_con_ronda("PUBLISHED")

    resp = app.test_client().post("/backend/api/v1/ecoes/%d/start" % ecoe_id)

    assert resp.status_code == 504, resp.get_data(as_text=True)
    assert "no responde" in resp.get_data(as_text=True)


def test_with_admin_user_restaura_el_cargador_original():
    from app.auth import login_manager

    original = login_manager._request_callback
    gen = _fixture_sin_decorar()
    next(gen)
    assert login_manager._request_callback is not original
    with pytest.raises(StopIteration):
        next(gen)
    assert login_manager._request_callback is original


def _fixture_sin_decorar():
    import tests.conftest as conftest

    fn = conftest.test_with_admin_user
    fn = getattr(fn, "__wrapped__", None) or getattr(fn, "__pytest_wrapped__").obj
    return fn(None)
