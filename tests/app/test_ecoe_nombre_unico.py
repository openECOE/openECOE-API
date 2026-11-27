import uuid

import pytest

API = "/backend/api/v1/ecoes"
MSG = "Ya existe una ECOE con ese nombre en la organización"


def _org_y_usuario():
    from app.model.User import User

    user = User.query.filter_by(email="admin@openecoe.es").first()
    return user.id_organization, user.id


def _crear(nombre, id_org=None, estado=None):
    from app.model import db
    from app.model.ECOE import ECOE, ECOEstatus

    org, user = _org_y_usuario()
    ecoe = ECOE(name=nombre, id_organization=id_org or org, id_coordinator=user)
    if estado:
        ecoe.status = ECOEstatus(estado)
    db.session.add(ecoe)
    db.session.commit()
    return ecoe.id


def _otra_org():
    from app.model import db
    from app.model.Organization import Organization

    org = Organization.query.filter_by(name="Otra organización f6").first()
    if org is None:
        org = Organization(name="Otra organización f6")
        db.session.add(org)
        db.session.commit()
    return org.id


def _total(nombre_normalizado):
    from app.model.ECOE import ECOE

    return sum(1 for e in ECOE.query.all() if (e.name or "").strip().lower() == nombre_normalizado)


def _post(app, nombre):
    return app.test_client().post(API, json={"name": nombre})


def test_crear_duplicado_ignora_mayusculas_y_espacios(app, test_with_admin_user):
    _crear("Pruebas")

    resp = _post(app, "pruebas  ")

    assert resp.status_code == 409, resp.get_data(as_text=True)
    assert resp.get_json()["message"] == MSG
    assert _total("pruebas") == 1


def test_crear_duplicado_de_archivada_da_409(app, test_with_admin_user):
    _crear("Archivada f6", estado="ARCHIVED")

    resp = _post(app, "ARCHIVADA F6")

    assert resp.status_code == 409
    assert _total("archivada f6") == 1


def test_crear_mismo_nombre_en_otra_organizacion_se_permite(app, test_with_admin_user):
    _crear("Otra org f6", id_org=_otra_org())

    resp = _post(app, "Otra org f6")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _total("otra org f6") == 2


def test_crear_nombre_nuevo_funciona(app, test_with_admin_user):
    resp = _post(app, "Nombre nuevo f6")

    assert resp.status_code == 200, resp.get_data(as_text=True)


def test_renombrar_con_nombre_de_otra_da_409(app, test_with_admin_user):
    _crear("Existente f6")
    ecoe_id = _crear("Para renombrar f6")

    resp = app.test_client().patch("%s/%d" % (API, ecoe_id), json={"name": " existente F6 "})

    assert resp.status_code == 409
    assert resp.get_json()["message"] == MSG


def test_renombrar_a_nombre_libre_y_a_si_misma_funciona(app, test_with_admin_user):
    ecoe_id = _crear("Mi nombre f6")
    client = app.test_client()

    assert client.patch("%s/%d" % (API, ecoe_id), json={"name": "MI NOMBRE F6"}).status_code == 200
    assert client.patch("%s/%d" % (API, ecoe_id), json={"name": "Libre f6"}).status_code == 200


def test_patch_sin_cambiar_nombre_funciona_con_duplicado_heredado(app, test_with_admin_user):
    _crear("Heredada f6")
    ecoe_id = _crear("Heredada f6")
    client = app.test_client()

    resp = client.patch("%s/%d" % (API, ecoe_id), json={"description": "nueva descripción"})
    assert resp.status_code == 200, resp.get_data(as_text=True)

    resp = client.patch("%s/%d" % (API, ecoe_id), json={"name": "Heredada f6", "description": "otra"})
    assert resp.status_code == 200, resp.get_data(as_text=True)


def test_restaurar_de_archivo_con_duplicado_no_se_bloquea(app, test_with_admin_user):
    _crear("Restaurar f6")
    archivada = _crear("Restaurar f6", estado="ARCHIVED")

    resp = app.test_client().post("%s/archive/%d/restore" % (API, archivada))

    assert resp.status_code == 200, resp.get_data(as_text=True)


def test_clonar_genera_nombre_que_no_choca(app, test_with_admin_user):
    from app.model.ECOE import ECOE

    ecoe_id = _crear("Clonable f6")
    client = app.test_client()

    assert client.post("%s/%d/clone" % (API, ecoe_id)).status_code == 200
    assert client.post("%s/%d/clone" % (API, ecoe_id)).status_code == 200

    nombres = sorted(e.name for e in ECOE.query.filter(ECOE.name.like("Clonable f6%")))
    assert nombres == ["Clonable f6", "Clonable f6 Copia", "Clonable f6 Copia Copia"]


def test_clonar_nombre_por_defecto_ignora_mayusculas_de_otra(app, test_with_admin_user):
    ecoe_id = _crear("Mayus f6")
    _crear("mayus f6 copia")

    resp = app.test_client().post("%s/%d/clone" % (API, ecoe_id))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _total("mayus f6 copia copia") == 1


def _fichero():
    return {"areas": [], "stations": [], "shifts": [], "rounds": [], "stages": []}


def test_importar_duplicado_da_409(app, test_with_admin_user):
    _crear("Importada f6")

    resp = app.test_client().post(API + "/import?name=%20IMPORTADA%20f6", json=_fichero())

    assert resp.status_code == 409, resp.get_data(as_text=True)
    assert resp.get_json()["message"] == MSG
    assert _total("importada f6") == 1


def test_importar_nombre_libre_funciona(app, test_with_admin_user):
    resp = app.test_client().post(API + "/import?name=Importada%20libre%20f6", json=_fichero())

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _total("importada libre f6") == 1


def test_helper_excluye_la_propia_ecoe(app, test_with_admin_user):
    from app.model.ECOE import ECOE

    org, _ = _org_y_usuario()
    ecoe_id = _crear("Helper f6")

    assert ECOE.name_exists("helper f6", org) is True
    assert ECOE.name_exists("helper f6", org, exclude_id=ecoe_id) is False


def test_clonar_ecoe_sin_nombre_no_da_500(app, test_with_admin_user):
    from app.model import db
    from app.model.ECOE import ECOE

    ecoe_id = _crear("temporal f6")
    ECOE.query.get(ecoe_id).name = None
    db.session.commit()

    resp = app.test_client().post("%s/%d/clone" % (API, ecoe_id))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert ECOE.query.filter(ECOE.name == "ECOE").count() >= 1


def test_clonar_ecoe_de_otra_organizacion_valida_en_la_del_usuario(app, test_with_admin_user):
    base = "Ajena f6 " + uuid.uuid4().hex[:8]
    ajena = _crear(base, id_org=_otra_org())
    _crear(base)  # misma organización del usuario: el clon creado ahí no puede chocar

    resp = app.test_client().post("%s/%d/clone" % (API, ajena))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _total(base.lower() + " copia") == 1


@pytest.mark.parametrize("query", ["?name=", "?name=%20%20", ""])
def test_importar_con_nombre_vacio_da_400(app, test_with_admin_user, query):
    resp = app.test_client().post(API + "/import" + query, json=_fichero())

    assert resp.status_code == 400, resp.get_data(as_text=True)
    assert resp.get_json()["message"] == "El nombre de la ECOE no puede estar vacío"
