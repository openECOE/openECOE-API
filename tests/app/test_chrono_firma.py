import json
from types import SimpleNamespace

import pytest
import requests

from chrono import chrono_app
from chrono import routes
from chrono.classes import Manager
from configs.chrono_signature import CHRONO_KEY_HEADER, sign_request


def _secret():
    return chrono_app.config["SECRET_KEY"]


def _config(ecoe_id=901, rounds=(9011, 9012), tfc="tfc-prueba"):
    return {
        "ecoe": {"id": ecoe_id, "name": "ECOE", "organization": 1, "organization_name": "Org",
                 "time_start": "2026-01-01 10:00:00 GMT+0000"},
        "rounds": [{"id": r, "name": "R%d" % r} for r in rounds],
        "rounds_id": list(rounds),
        "reruns": 2,
        "schedules": [{"name": "E1", "duration": 60, "order": 1,
                       "events": [{"t": 5, "message": "m", "sound": None, "stations": [0, 1],
                                   "is_countdown": False}]}],
        "tfc": tfc,
    }


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Cliente del cronómetro con un directorio temporal (al importar chrono se recarga CHRONO_DIR)."""
    monkeypatch.setattr(Manager, "path", f"{tmp_path}/")
    monkeypatch.setattr(Manager, "file_template", f"{tmp_path}/config_ecoe_%d.json")
    monkeypatch.setattr(chrono_app, "ecoes", [], raising=False)
    monkeypatch.setitem(chrono_app.config, "SECRET_KEY", "clave-de-prueba")
    monkeypatch.setattr(routes.socketio, "start_background_task", lambda target, **kw: None)
    return chrono_app.test_client()


def _post(client, path, body=b"", key="ok", extra=None):
    headers = dict(extra or {})
    if key == "ok":
        headers[CHRONO_KEY_HEADER] = sign_request(_secret(), "POST", path, body)
    elif key is not None:
        headers[CHRONO_KEY_HEADER] = key
    return client.post(path, data=body, content_type="application/json", headers=headers)


def _load(client, config):
    return _post(client, "/load", json.dumps(config).encode())


def _en_disco(tmp_path, ecoe_id):
    return (tmp_path / f"config_ecoe_{ecoe_id}.json").exists()


# --- firma ---

@pytest.mark.parametrize("ruta", ["/load", "/start/901"])
def test_firma_sin_cabecera_erronea_o_cuerpo_cambiado_da_401(client, ruta):
    body = json.dumps(_config()).encode() if ruta == "/load" else b""
    extra = {"tfc": "tfc-prueba"}

    assert _post(client, ruta, body, key=None, extra=extra).status_code == 401
    assert _post(client, ruta, body, key="00" * 32, extra=extra).status_code == 401
    firma = sign_request(_secret(), "POST", ruta, body)
    cambiado = body + b" " if body else b"x"
    r = client.post(ruta, data=cambiado, content_type="application/json",
                    headers={CHRONO_KEY_HEADER: firma, **extra})
    assert r.status_code == 401
    assert Manager.find_ecoe(901) is None


def test_firma_buena_en_load_y_start(client):
    assert _load(client, _config()).status_code == 200
    assert Manager.find_ecoe(901) is not None

    assert _post(client, "/start/901", extra={"tfc": "tfc-prueba"}).status_code == 200


def test_firma_buena_pero_tfc_incorrecto_o_vacio_da_401(client):
    assert _load(client, _config()).status_code == 200
    assert _post(client, "/start/901", extra={"tfc": "otro"}).status_code == 401
    assert _post(client, "/start/901", extra={"tfc": ""}).status_code == 401
    assert _post(client, "/start/901").status_code == 401


def test_firma_con_secret_vacio_rechaza_siempre(client, monkeypatch):
    monkeypatch.setitem(chrono_app.config, "SECRET_KEY", "")
    firma = sign_request("", "POST", "/load", b"{}")
    r = client.post("/load", data=b"{}", content_type="application/json", headers={CHRONO_KEY_HEADER: firma})
    assert r.status_code == 401


def test_firma_de_una_ruta_no_sirve_para_otra(client):
    assert _load(client, _config(1, rounds=(11,), tfc="t")).status_code == 200
    firma_start = sign_request(_secret(), "POST", "/start/1", b"")
    r = client.post("/pause/1", headers={CHRONO_KEY_HEADER: firma_start, "tfc": "t"})
    assert r.status_code == 401


def test_firma_separa_ruta_y_cuerpo():
    assert sign_request("k", "POST", "/start/1", b"2") != sign_request("k", "POST", "/start/12", b"")


def test_firma_depende_de_metodo_y_ruta():
    assert sign_request("k", "POST", "/start/1") != sign_request("k", "POST", "/start/2")
    assert sign_request("k", "POST", "/start/1") != sign_request("k", "DELETE", "/start/1")


def test_lecturas_no_exigen_firma(client):
    assert client.get("/configurations").status_code == 200
    assert client.get("/rounds-status/901").status_code == 404


# --- rutas retiradas ---

@pytest.mark.parametrize("ruta", ["/admin", "/1/1"])
def test_rutas_antiguas_no_existen(client, ruta):
    assert client.get(ruta).status_code == 404


# --- validación de /load ---

def test_load_invalido_da_400_y_conserva_la_configuracion(client, tmp_path):
    assert _load(client, _config()).status_code == 200
    antes = Manager.find_ecoe(901)

    assert _load(client, {"ecoe": {"id": 901}}).status_code == 400

    assert Manager.find_ecoe(901) is antes
    assert _en_disco(tmp_path, 901)
    assert json.loads((tmp_path / "config_ecoe_901.json").read_text())["tfc"] == "tfc-prueba"


@pytest.mark.parametrize("cambio", [
    lambda c: c.update(tfc=None),
    lambda c: c.update(tfc=""),
    lambda c: c.update(rounds=[{"id": 0}]),
    lambda c: c.update(rounds=[{"id": "1"}]),
    lambda c: c.update(rounds=[{"id": 5}, {"id": 5}]),
    lambda c: c.update(rounds=[{"id": i} for i in range(1, 502)]),
    lambda c: c["schedules"][0].update(duration=0),
    lambda c: c["schedules"][0].update(duration=4 * 3600 + 1),
    lambda c: c["schedules"][0].update(events=[{"t": 1, "message": "m", "sound": None, "stations": []}] * 20001),
    lambda c: c.update(schedules=[c["schedules"][0]] * 501),
    lambda c: c.update(reruns=-1),
    lambda c: c.update(reruns=1001),
    lambda c: c["ecoe"].update(id=True),
    lambda c: c["ecoe"].update(id=2 ** 31),
    lambda c: c.update(rounds=[{"id": 2 ** 31}]),
    lambda c: c.update(schedules=[
        {"name": "E", "duration": 60, "events": [{"t": 1, "message": "m", "sound": None, "stations": []}] * 20000}
    ] * 6),
])
def test_load_con_esquema_invalido_da_400(client, cambio):
    config = _config()
    cambio(config)
    assert _load(client, config).status_code == 400
    assert Manager.find_ecoe(901) is None


def test_load_acepta_textos_nulos(client):
    config = _config()
    config["ecoe"]["name"] = None
    config["ecoe"]["organization_name"] = None
    config["rounds"][0]["name"] = None
    config["schedules"][0]["events"][0]["message"] = None
    config["schedules"][0]["events"][0]["sound"] = None
    assert _load(client, config).status_code == 200


def test_load_acepta_organizacion_y_hora_nulas(client):
    config = _config()
    config["ecoe"]["organization"] = None
    config["ecoe"]["time_start"] = None
    assert _load(client, config).status_code == 200


def test_load_con_ronda_de_otra_ecoe_da_409_y_no_cambia_nada(client, tmp_path):
    assert _load(client, _config(901, rounds=(9011,))).status_code == 200
    assert _load(client, _config(902, rounds=(9011, 9021))).status_code == 409
    assert Manager.find_ecoe(902) is None
    assert not _en_disco(tmp_path, 902)
    assert Manager.find_ecoe(901) is not None


def test_load_ronda_ajena_deja_intacta_la_ecoe_cargada_y_recargar_la_misma_funciona(client, tmp_path):
    assert _load(client, _config(901, rounds=(9011,), tfc="uno")).status_code == 200
    antes = Manager.find_ecoe(901)
    contenido = (tmp_path / "config_ecoe_901.json").read_text()

    assert _load(client, _config(902, rounds=(9011,), tfc="otro")).status_code == 409

    assert Manager.find_ecoe(901) is antes
    assert Manager.find_ecoe(902) is None
    assert (tmp_path / "config_ecoe_901.json").read_text() == contenido
    assert not _en_disco(tmp_path, 902)
    # Cargar de nuevo la misma ECOE con la misma ronda es una recarga, no una colisión.
    assert _load(client, _config(901, rounds=(9011,), tfc="dos")).status_code == 200
    assert Manager.find_ecoe(901).tfc == "dos"


def test_load_valido_reemplaza_la_configuracion_anterior(client):
    assert _load(client, _config(901, rounds=(9011,), tfc="uno")).status_code == 200
    assert _load(client, _config(901, rounds=(9011, 9012), tfc="dos")).status_code == 200
    ecoes = [e for e in chrono_app.ecoes if e.id == 901]
    assert len(ecoes) == 1 and ecoes[0].tfc == "dos" and len(ecoes[0].rounds) == 2


# --- token en la API ---

def _respuesta(status):
    return SimpleNamespace(status_code=status, url="http://c/load", reason="x", text="")


def test_load_config_no_rota_el_token_si_el_cronometro_rechaza(app, monkeypatch):
    from flask_potion.exceptions import BackendConflict

    from app.model import db
    from app.model.ECOE import ECOE

    ecoe = ECOE.query.first()
    ecoe.chrono_token = "token-anterior"
    db.session.commit()
    monkeypatch.setattr(requests, "post", lambda *a, **kw: _respuesta(409))

    with pytest.raises(BackendConflict):
        ecoe.load_config()

    db.session.rollback()
    db.session.refresh(ecoe)
    assert ecoe.chrono_token == "token-anterior"


def test_load_config_rota_y_firma_si_el_cronometro_acepta(app, monkeypatch):
    from app.model import db
    from app.model.ECOE import ECOE

    ecoe = ECOE.query.first()
    ecoe.chrono_token = "token-anterior"
    db.session.commit()
    vistos = {}

    def falso(*args, **kwargs):
        vistos.update(kwargs)
        return _respuesta(200)

    monkeypatch.setattr(requests, "post", falso)

    ecoe.load_config()

    db.session.rollback()
    db.session.refresh(ecoe)
    assert ecoe.chrono_token != "token-anterior"
    enviado = json.loads(vistos["data"])
    assert enviado["tfc"] == ecoe.chrono_token
    esperada = sign_request(app.config["SECRET_KEY"], "POST", "/load", vistos["data"])
    assert vistos["headers"][CHRONO_KEY_HEADER] == esperada


def test_llamadas_de_control_de_la_api_llevan_firma_valida(app, monkeypatch):
    from app.model.ECOE import ECOE

    ecoe = ECOE.query.first()
    ecoe.chrono_token = "t"
    llamadas = []

    def falso(method):
        def _f(url, **kwargs):
            llamadas.append((method, url, kwargs))
            return _respuesta(200)
        return _f

    monkeypatch.setattr(requests, "post", falso("POST"))
    monkeypatch.setattr(requests, "delete", falso("DELETE"))

    ecoe.start()
    ecoe.pause(round_id=3)
    ecoe.play()
    ecoe.abort()
    ecoe.loop(True)
    ecoe.delete_config()

    assert len(llamadas) == 6
    for method, url, kwargs in llamadas:
        ruta = "/" + url.split("/", 3)[3]
        body = kwargs.get("data", b"")
        assert kwargs["headers"][CHRONO_KEY_HEADER] == sign_request(app.config["SECRET_KEY"], method, ruta, body)
