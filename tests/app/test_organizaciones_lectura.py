import pytest

from tests.app.test_permisos_organizacion import API, _auth, datos, limpiar_g  # noqa: F401


@pytest.mark.usefixtures("client_class")
class TestOrganizacionesLectura:
    def _get(self, who, ruta):
        return self.client.get(f"{API}/{ruta}", headers=_auth(who.email))

    @pytest.mark.parametrize("quien", ["eval_a", "admin_a"])
    def test_lista_solo_la_suya(self, datos, quien):
        r = self._get(datos[quien], "organizations")
        assert r.status_code == 200
        ids = {o["name"] for o in r.get_json()}
        assert ids == {datos["org_a"].name}

    @pytest.mark.parametrize("quien", ["eval_a", "admin_a"])
    def test_otra_organizacion_da_404(self, datos, quien):
        assert self._get(datos[quien], "organizations/%d" % datos["org_b"].id).status_code == 404
        assert self._get(datos[quien], "organizations/%d" % datos["org_a"].id).status_code == 200

    def test_superadmin_las_lista_todas(self, datos):
        r = self._get(datos["superadmin"], "organizations")
        assert r.status_code == 200
        ids = {o["name"] for o in r.get_json()}
        assert {datos["org_a"].name, datos["org_b"].name} <= ids
        assert self._get(datos["superadmin"], "organizations/%d" % datos["org_b"].id).status_code == 200
