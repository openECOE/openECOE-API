import uuid

import pytest

from tests.app.test_permisos_organizacion import API, _auth, datos, limpiar_g  # noqa: F401

JSON_MINIMO = {"areas": [], "stations": [], "rounds": [], "shifts": [], "stages": []}


def _importar(client, quien, nombre):
    return client.post(f"{API}/ecoes/import?name={nombre}", json=JSON_MINIMO, headers=_auth(quien.email))


@pytest.mark.usefixtures("client_class")
class TestImportarEcoe:
    def test_admin_importa_en_su_organizacion(self, datos):
        from app.model import db
        from app.model.ECOE import ECOE, ECOEstatus

        admin = datos["admin_a"]
        nombre = f"Importada {uuid.uuid4().hex[:8]}"
        r = _importar(self.client, admin, nombre)
        assert r.status_code == 200

        db.session.expire_all()
        ecoe = ECOE.query.filter_by(name=nombre).one()
        assert ecoe.id_organization == datos["org_a"].id
        assert ecoe.status == ECOEstatus.DRAFT
        assert ecoe.id_coordinator == admin.id

    def test_usuario_sin_roles_recibe_403_y_no_crea_nada(self, datos):
        from app.model import db
        from app.model.ECOE import ECOE

        nombre = f"NoDebe {uuid.uuid4().hex[:8]}"
        r = _importar(self.client, datos["sin_roles"], nombre)
        assert r.status_code == 403

        db.session.expire_all()
        assert ECOE.query.filter_by(name=nombre).count() == 0

    def test_superadmin_importa(self, datos):
        from app.model import db
        from app.model.ECOE import ECOE

        nombre = f"Super {uuid.uuid4().hex[:8]}"
        r = _importar(self.client, datos["superadmin"], nombre)
        assert r.status_code == 200

        db.session.expire_all()
        assert ECOE.query.filter_by(name=nombre).count() == 1
