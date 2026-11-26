import base64
import uuid

import pytest

PASSWORD = "1234567890"
API_PREFIX = "/backend/api/v1"


def _auth(email):
    token = base64.b64encode(f"{email}:{PASSWORD}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def _user(org, email, roles=(), perms=()):
    from app.model import db
    from app.model.User import Permission, Role, User

    user = User()
    user.id_organization = org.id
    user.email = email
    user.password = "x"
    user.name = "T"
    user.surname = "T"
    db.session.add(user)
    db.session.flush()
    user.encode_password(PASSWORD)
    for role in roles:
        db.session.add(Role(id_user=user.id, name=role))
    for name, id_object, obj in perms:
        db.session.add(
            Permission(id_user=user.id, name=name, id_object=id_object, object=obj)
        )
    db.session.flush()
    return user


@pytest.fixture(autouse=True)
def limpiar_g():
    """El contexto de app es de sesión: se descarta el usuario cacheado en `g`."""
    from flask import g

    def _limpiar():
        for clave in ("_login_user", "identity"):
            g.pop(clave, None)

    _limpiar()
    yield
    _limpiar()


@pytest.fixture
def datos():
    from app.model import db
    from app.model.ECOE import ECOE
    from app.model.Job import Job
    from app.model.Organization import Organization
    from app.model.Station import Station
    from app.model.User import PermissionType, User

    sufijo = uuid.uuid4().hex[:8]
    org = Organization.query.first()
    superadmin = User.query.filter_by(email="admin@openecoe.es").first()
    superadmin.encode_password(PASSWORD)
    ecoe = ECOE(name=f"ECOE jobs {sufijo}", id_organization=org.id, id_coordinator=superadmin.id)
    db.session.add(ecoe)
    db.session.flush()
    station = Station(
        id_ecoe=ecoe.id, name=f"Est jobs {sufijo}", order=1, id_manager=superadmin.id
    )
    db.session.add(station)
    job_reports = Job(id=f"jr-{sufijo}", name="r", description="r", user_id=superadmin.id)
    job_csv = Job(id=f"jc-{sufijo}", name="c", description="c", user_id=superadmin.id)
    db.session.add_all([job_reports, job_csv])
    db.session.flush()
    ecoe.id_job_reports = job_reports.id
    ecoe.id_job_csv = job_csv.id
    evaluador = _user(
        org,
        f"eval-{sufijo}@test.es",
        perms=[
            (PermissionType.READ, ecoe.id, "ecoes"),
            (PermissionType.EVALUATE, station.id, "stations"),
        ],
    )
    db.session.commit()
    return {
        "ecoe": ecoe,
        "evaluador": evaluador,
        "superadmin": superadmin,
        "job_reports": job_reports,
        "job_csv": job_csv,
        "org": org,
        "sufijo": sufijo,
        "email": f"eval-{sufijo}@test.es",
    }


@pytest.mark.usefixtures("client_class")
class TestEcoeJobVisibility:
    def test_evaluador_recibe_jobs_null(self, datos):
        r = self.client.get(
            f"{API_PREFIX}/ecoes/{datos['ecoe'].id}", headers=_auth(datos["email"])
        )
        assert r.status_code == 200
        assert r.json["job_reports"] is None
        assert r.json["job_csv"] is None

    def test_superadmin_recibe_jobs_con_ref(self, datos):
        r = self.client.get(
            f"{API_PREFIX}/ecoes/{datos['ecoe'].id}",
            headers=_auth("admin@openecoe.es"),
        )
        assert r.status_code == 200
        assert r.json["job_reports"] == {"$ref": f"{API_PREFIX}/jobs/{datos['job_reports'].id}"}
        assert r.json["job_csv"] == {"$ref": f"{API_PREFIX}/jobs/{datos['job_csv'].id}"}

    def _jobs(self, email, datos):
        r = self.client.get(
            f"{API_PREFIX}/ecoes/{datos['ecoe'].id}", headers=_auth(email)
        )
        assert r.status_code == 200
        return r.json["job_reports"], r.json["job_csv"]

    def _refs(self, datos):
        return (
            {"$ref": f"{API_PREFIX}/jobs/{datos['job_reports'].id}"},
            {"$ref": f"{API_PREFIX}/jobs/{datos['job_csv'].id}"},
        )

    def test_campo_vinculado_al_recurso_ecoes(self):
        from app.api import api

        campo = api.resources["ecoes"].schema.fields["job_reports"]
        assert campo.resource.meta.name == "ecoes"
        assert campo.target.meta.name == "jobs"

    def test_coordinador_recibe_jobs(self, datos):
        from app.model import db

        # coordinador sin rol ni permisos: solo es el campo `user` de la ECOE
        otro = _user(datos["org"], f"coord-{datos['sufijo']}@test.es")
        datos["ecoe"].id_coordinator = otro.id
        db.session.commit()
        assert self._jobs(otro.email, datos) == self._refs(datos)

    def test_permiso_manage_recibe_jobs(self, datos):
        from app.model import db
        from app.model.User import PermissionType

        u = _user(
            datos["org"], f"mng-{datos['sufijo']}@test.es",
            perms=[
                (PermissionType.READ, datos["ecoe"].id, "ecoes"),
                (PermissionType.MANAGE, datos["ecoe"].id, "ecoes"),
            ],
        )
        db.session.commit()
        assert self._jobs(u.email, datos) == self._refs(datos)

    def test_rol_administrador_con_read_recibe_jobs(self, datos):
        from app.model import db
        from app.model.User import PermissionType, RoleType

        u = _user(
            datos["org"], f"adm-{datos['sufijo']}@test.es",
            roles=[RoleType.ADMIN],
            perms=[(PermissionType.READ, datos["ecoe"].id, "ecoes")],
        )
        db.session.commit()
        assert self._jobs(u.email, datos) == self._refs(datos)

    def test_evaluador_sigue_con_jobs_null(self, datos):
        assert self._jobs(datos["email"], datos) == (None, None)

    def test_evaluador_sigue_sin_leer_jobs_ni_users(self, datos):
        h = _auth(datos["email"])
        r = self.client.get(f"{API_PREFIX}/jobs/{datos['job_reports'].id}", headers=h)
        assert r.status_code == 404
        r = self.client.get(f"{API_PREFIX}/users/{datos['superadmin'].id}", headers=h)
        assert r.status_code == 404

    def test_evaluador_lista_y_lee_ecoes(self, datos):
        h = _auth(datos["email"])
        assert self.client.get(f"{API_PREFIX}/ecoes", headers=h).status_code == 200
        r = self.client.get(f"{API_PREFIX}/ecoes/{datos['ecoe'].id}", headers=h)
        assert r.status_code == 200

    def test_listado_oculta_jobs_al_evaluador(self, datos):
        r = self.client.get(f"{API_PREFIX}/ecoes", headers=_auth(datos["email"]))
        mias = [e for e in r.json if e["$uri"].endswith(f"/ecoes/{datos['ecoe'].id}")]
        assert mias and mias[0]["job_reports"] is None and mias[0]["job_csv"] is None

    def test_patch_servidor_de_id_job_reports_no_se_rompe(self, app, datos):
        from app.api import api
        from app.api.ecoe import Location
        from app.model import db
        from app.model.ECOE import ECOE

        ecoe_id = datos["ecoe"].id
        nuevo = datos["job_csv"].id
        with app.test_request_context(headers=_auth("admin@openecoe.es")):
            app.preprocess_request()
            manager = api.resources["ecoes"].manager
            item = manager.read(ecoe_id, source=Location.INSTANCES_ONLY)
            manager.update(item, {"id_job_reports": nuevo})
        db.session.commit()
        assert ECOE.query.get(ecoe_id).id_job_reports == nuevo
