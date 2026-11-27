import pytest
import requests


def _ecoe(estado, con_token=True):
    from app.model import db
    from app.model.ECOE import ECOE, ECOEstatus
    from app.model.Round import Round

    ecoe = ECOE.query.filter_by(name="Test ECOE 2").first()
    ecoe.status = ECOEstatus(estado)
    ecoe.chrono_token = "t" if con_token else None
    if not ecoe.rounds:
        db.session.add(Round(id_ecoe=ecoe.id, round_code="R1", description="R1"))
    db.session.commit()
    return ecoe.id


def _leer(ecoe_id):
    from app.model import db
    from app.model.ECOE import ECOE

    db.session.expire_all()
    ecoe = ECOE.query.get(ecoe_id)
    return ecoe.status.value, ecoe.chrono_token


@pytest.fixture
def delete_config(monkeypatch):
    """Sustituye delete_config y cuenta las llamadas."""
    from app.model.ECOE import ECOE

    llamadas = []

    def falso(self):
        llamadas.append(self.id)
        self.chrono_token = None

    monkeypatch.setattr(ECOE, "delete_config", falso)
    return llamadas


def _status(monkeypatch, resultado):
    from app.model.ECOE import ECOE

    def falso(self):
        if isinstance(resultado, Exception):
            raise resultado
        return resultado

    monkeypatch.setattr(ECOE, "chrono_status", falso)


def _llamar(app, accion, ecoe_id):
    cli = app.test_client()
    base = "/backend/api/v1/ecoes/%d" % ecoe_id
    if accion == "draft":
        return cli.post(base + "/draft")
    return cli.delete(base)


ACCIONES = [("draft", "DRAFT"), ("archive", "ARCHIVED")]


@pytest.mark.parametrize("accion, final", ACCIONES)
@pytest.mark.parametrize("ronda", ["RUNNING", "PAUSED"])
def test_ronda_activa_devuelve_409_y_no_cambia_nada(
    app, test_with_admin_user, monkeypatch, delete_config, accion, final, ronda
):
    ecoe_id = _ecoe("PUBLISHED")
    _status(monkeypatch, {"1": "CREATED", "2": ronda})

    resp = _llamar(app, accion, ecoe_id)

    assert resp.status_code == 409, resp.get_data(as_text=True)
    assert delete_config == []
    assert _leer(ecoe_id) == ("PUBLISHED", "t")
    texto = resp.get_data(as_text=True)
    assert str(ecoe_id) in texto and "cronometro activo" in texto
    assert ("borrador" in texto) == (accion == "draft")
    assert ("archivar" in texto) == (accion == "archive")


@pytest.mark.parametrize("accion, final", ACCIONES)
def test_rondas_sin_actividad_cambian_y_borran_config(
    app, test_with_admin_user, monkeypatch, delete_config, accion, final
):
    ecoe_id = _ecoe("PUBLISHED")
    _status(monkeypatch, {"1": "CREATED", "2": "ABORTED", "3": "FINISHED"})

    resp = _llamar(app, accion, ecoe_id)

    assert resp.status_code in (200, 204), resp.get_data(as_text=True)
    assert delete_config == [ecoe_id]
    assert _leer(ecoe_id) == (final, None)


@pytest.mark.parametrize("accion, final", ACCIONES)
@pytest.mark.parametrize(
    "error",
    [
        pytest.param(lambda: __import__("app.model.ECOE", fromlist=["x"]).ChronoNotFound(url="u"), id="inaccesible"),
        pytest.param(lambda: __import__("app.model.ECOE", fromlist=["x"]).ChronoTimeout(url="u"), id="timeout"),
        pytest.param(lambda: __import__("flask_potion.exceptions", fromlist=["x"]).BackendConflict(err_chrono={"status_code": 404}), id="404"),
    ],
)
def test_cronometro_inaccesible_o_sin_estado_permite_cambiar(
    app, test_with_admin_user, monkeypatch, delete_config, accion, final, error
):
    ecoe_id = _ecoe("PUBLISHED")
    _status(monkeypatch, error())

    resp = _llamar(app, accion, ecoe_id)

    assert resp.status_code in (200, 204), resp.get_data(as_text=True)
    assert _leer(ecoe_id)[0] == final


@pytest.mark.parametrize("accion, final", ACCIONES)
def test_timeout_real_de_requests_permite_cambiar(
    app, test_with_admin_user, monkeypatch, accion, final
):
    def lento(*args, **kwargs):
        raise requests.exceptions.ReadTimeout()

    for name in ("post", "get", "delete"):
        monkeypatch.setattr(requests, name, lento)
    ecoe_id = _ecoe("PUBLISHED")

    resp = _llamar(app, accion, ecoe_id)

    assert resp.status_code in (200, 204), resp.get_data(as_text=True)
    assert _leer(ecoe_id)[0] == final


def test_archivar_con_ronda_activa_no_aparece_en_archivadas(
    app, test_with_admin_user, monkeypatch, delete_config
):
    ecoe_id = _ecoe("PUBLISHED")
    _status(monkeypatch, {"1": "RUNNING"})

    assert _llamar(app, "archive", ecoe_id).status_code == 409

    resp = app.test_client().get("/backend/api/v1/ecoes/archive")
    assert resp.status_code == 200
    assert ecoe_id not in [e["$id"] for e in resp.get_json()]


def test_restaurar_y_archivar_desde_borrador_no_se_bloquean(
    app, test_with_admin_user, monkeypatch, delete_config
):
    ecoe_id = _ecoe("ARCHIVED")
    _status(monkeypatch, {"1": "RUNNING"})

    resp = app.test_client().post("/backend/api/v1/ecoes/archive/%d/restore" % ecoe_id)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _leer(ecoe_id)[0] == "DRAFT"

    resp = _llamar(app, "archive", ecoe_id)
    assert resp.status_code == 204, resp.get_data(as_text=True)
    assert _leer(ecoe_id)[0] == "ARCHIVED"


@pytest.mark.parametrize("cuerpo", ["esto no es json", "[\"RUNNING\"]"], ids=["no_json", "lista"])
def test_respuesta_no_valida_del_cronometro_permite_borrador(
    app, test_with_admin_user, monkeypatch, cuerpo
):
    class Respuesta:
        status_code = 200
        text = cuerpo

        def json(self):
            import json

            return json.loads(cuerpo)

    monkeypatch.setattr(requests, "get", lambda *a, **k: Respuesta())
    monkeypatch.setattr(requests, "delete", lambda *a, **k: (_ for _ in ()).throw(requests.exceptions.ConnectionError()))
    ecoe_id = _ecoe("PUBLISHED")

    resp = _llamar(app, "draft", ecoe_id)

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _leer(ecoe_id)[0] == "DRAFT"
