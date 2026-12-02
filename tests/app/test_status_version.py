import pytest

VERSION_URL = "/backend/status/version"
OTHER_URL = "/backend/status/"


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def sin_entorno(monkeypatch):
    for name in ("OPENECOE_VERSION", "OPENECOE_COMMIT", "OPENECOE_BUILD_DATE"):
        monkeypatch.delenv(name, raising=False)


def test_version_valores_por_defecto(client, sin_entorno):
    response = client.get(VERSION_URL)

    assert response.status_code == 200
    assert response.get_json() == {"component": "api", "version": "develop", "commit": "-", "build_date": "-"}
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-OpenECOE-Version"] == "develop"


def test_version_desde_entorno(client, monkeypatch):
    monkeypatch.setenv("OPENECOE_VERSION", "v1.2.3")
    monkeypatch.setenv("OPENECOE_COMMIT", "0123456789abcdef0123456789abcdef01234567")
    monkeypatch.setenv("OPENECOE_BUILD_DATE", "2026-12-02T10:00:00Z")

    response = client.get(VERSION_URL)

    assert response.status_code == 200
    assert response.get_json() == {
        "component": "api",
        "version": "v1.2.3",
        "commit": "0123456789abcdef0123456789abcdef01234567",
        "build_date": "2026-12-02T10:00:00Z",
    }
    assert response.headers["X-OpenECOE-Version"] == "v1.2.3 (0123456)"


def test_version_sin_autenticacion(client, sin_entorno):
    # Sin cabecera Authorization ni cookie de sesión.
    response = client.get(VERSION_URL)

    assert response.status_code == 200


def test_cabecera_en_otra_ruta(client, monkeypatch):
    monkeypatch.setenv("OPENECOE_VERSION", "develop")
    monkeypatch.setenv("OPENECOE_COMMIT", "abcdef1234567")

    response = client.get(OTHER_URL)

    assert response.headers["X-OpenECOE-Version"] == "develop (abcdef1)"
