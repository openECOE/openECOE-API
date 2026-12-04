import base64
import uuid

import pytest

PASSWORD = "1234567890"
API = "/backend/api/v1"


def _auth(email):
    # El contexto de app es de sesión: la identidad de Flask-Principal queda en `g`
    # y se reutilizaría en la petición siguiente aunque cambie el usuario.
    from flask import g

    for clave in ("_login_user", "identity"):
        g.pop(clave, None)
    token = base64.b64encode(f"{email}:{PASSWORD}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def _org(nombre):
    from app.model import db
    from app.model.Organization import Organization

    org = Organization(name=nombre)
    db.session.add(org)
    db.session.flush()
    return org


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
        db.session.add(Permission(id_user=user.id, name=name, id_object=id_object, object=obj))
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
def datos(app):
    from app.model import db
    from app.model.ECOE import ECOE
    from app.model.Job import Job
    from app.model.Station import Station
    from app.model.User import RoleType

    s = uuid.uuid4().hex[:8]
    org_a = _org(f"Org A {s}")
    org_b = _org(f"Org B {s}")
    admin_a = _user(org_a, f"admin-a-{s}@test.es", roles=[RoleType.ADMIN])
    admin_a2 = _user(org_a, f"admin-a2-{s}@test.es", roles=[RoleType.ADMIN])
    admin_b = _user(org_b, f"admin-b-{s}@test.es", roles=[RoleType.ADMIN])
    superadmin = _user(org_a, f"super-{s}@test.es", roles=[RoleType.SUPERADMIN])
    eval_a = _user(org_a, f"eval-a-{s}@test.es", roles=[RoleType.EVAL])
    eval_b = _user(org_b, f"eval-b-{s}@test.es", roles=[RoleType.EVAL])
    sin_roles = _user(org_a, f"sinroles-{s}@test.es")

    ecoe_a = ECOE(name=f"ECOE A {s}", id_organization=org_a.id, id_coordinator=admin_a.id)
    ecoe_b = ECOE(name=f"ECOE B {s}", id_organization=org_b.id, id_coordinator=admin_b.id)
    db.session.add_all([ecoe_a, ecoe_b])
    db.session.flush()
    est_a = Station(id_ecoe=ecoe_a.id, name=f"Est A {s}", order=1, id_manager=admin_a.id)
    est_b = Station(id_ecoe=ecoe_b.id, name=f"Est B {s}", order=1, id_manager=admin_b.id)
    db.session.add_all([est_a, est_b])
    job_b = Job(id=f"jb-{s}", name="r", description="r", user_id=admin_b.id)
    job_a = Job(id=f"ja-{s}", name="r", description="r", user_id=admin_a.id)
    db.session.add_all([job_a, job_b])
    db.session.commit()
    return {
        "s": s, "org_a": org_a, "org_b": org_b, "admin_a": admin_a, "admin_a2": admin_a2,
        "admin_b": admin_b, "superadmin": superadmin, "eval_a": eval_a, "eval_b": eval_b,
        "sin_roles": sin_roles, "ecoe_a": ecoe_a, "ecoe_b": ecoe_b, "est_a": est_a,
        "est_b": est_b, "job_a": job_a, "job_b": job_b,
    }


def _org_de_usuario_sigue(user_id, id_organization):
    """La organización del usuario en la base de datos no ha cambiado."""
    from app.model import db
    from app.model.User import User

    db.session.expire_all()
    assert db.session.get(User, user_id).id_organization == id_organization


def _roles_de(user_id):
    from app.model.User import Role

    return {r.name.value for r in Role.query.filter_by(id_user=user_id).all()}


@pytest.mark.usefixtures("client_class")
class TestPermisosOrganizacion:
    def _post(self, who, ruta, datos_json):
        return self.client.post(f"{API}/{ruta}", json=datos_json, headers=_auth(who.email))

    # --- roles ---
    def test_admin_no_se_da_superadmin(self, datos):
        a = datos["admin_a"]
        r = self._post(a, "roles", {"name": "superadmin", "user": a.id})
        assert r.status_code == 403
        assert "superadmin" not in _roles_de(a.id)
        # tampoco puede crear organizaciones
        r = self._post(a, "organizations", {"name": f"NoDebe {datos['s']}"})
        assert r.status_code == 403

    def test_admin_no_da_superadmin_a_otro(self, datos):
        r = self._post(datos["admin_a"], "roles", {"name": "superadmin", "user": datos["eval_a"].id})
        assert r.status_code == 403

    def test_usuario_sin_roles_no_se_da_administrator(self, datos):
        u = datos["sin_roles"]
        r = self._post(u, "roles", {"name": "administrator", "user": u.id})
        assert r.status_code == 403
        assert "administrator" not in _roles_de(u.id)

    def test_admin_da_rol_en_su_organizacion(self, datos):
        r = self._post(datos["admin_a"], "roles", {"name": "evaluator", "user": datos["sin_roles"].id})
        assert r.status_code == 200

    def test_admin_no_da_rol_en_otra_organizacion(self, datos):
        r = self._post(datos["admin_a"], "roles", {"name": "evaluator", "user": datos["admin_b"].id})
        assert r.status_code in (403, 404)

    def test_admin_no_borra_rol_de_otra_organizacion(self, datos):
        from app.model.User import Role

        rol = Role.query.filter_by(id_user=datos["admin_b"].id).first()
        r = self.client.delete(f"{API}/roles/{rol.id}", headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)
        assert "administrator" in _roles_de(datos["admin_b"].id)

    def test_superadmin_da_superadmin(self, datos):
        r = self._post(datos["superadmin"], "roles", {"name": "superadmin", "user": datos["eval_b"].id})
        assert r.status_code == 200

    # --- permisos ---
    def test_usuario_sin_roles_no_se_concede_permiso(self, datos):
        u = datos["sin_roles"]
        r = self._post(u, "permissions", {"name": "manage", "id_object": datos["ecoe_a"].id,
                                          "object": "ecoes", "user": u.id})
        assert r.status_code == 403

    def test_admin_concede_evaluate_en_su_organizacion(self, datos):
        r = self._post(datos["admin_a"], "permissions", {
            "name": "evaluate", "id_object": datos["est_a"].id,
            "object": "stations", "user": datos["eval_a"].id})
        assert r.status_code == 200
        # se mantiene la creación automática del read sobre la ECOE
        from app.model.User import Permission

        assert Permission.query.filter_by(
            id_user=datos["eval_a"].id, name="read", id_object=datos["ecoe_a"].id, object="ecoes"
        ).count() == 1

    def test_admin_no_concede_evaluate_en_estacion_de_otra_organizacion(self, datos):
        r = self._post(datos["admin_a"], "permissions", {
            "name": "evaluate", "id_object": datos["est_b"].id,
            "object": "stations", "user": datos["eval_a"].id})
        assert r.status_code == 403

    def test_admin_no_concede_permiso_a_usuario_de_otra_organizacion(self, datos):
        r = self._post(datos["admin_a"], "permissions", {
            "name": "read", "id_object": datos["ecoe_a"].id,
            "object": "ecoes", "user": datos["eval_b"].id})
        assert r.status_code in (403, 404)

    def test_admin_no_concede_permiso_sobre_objeto_desconocido(self, datos):
        r = self._post(datos["admin_a"], "permissions", {
            "name": "manage", "id_object": 1, "object": "cosas", "user": datos["eval_a"].id})
        assert r.status_code == 403

    def test_superadmin_concede_permiso_en_cualquier_organizacion(self, datos):
        r = self._post(datos["superadmin"], "permissions", {
            "name": "read", "id_object": datos["ecoe_b"].id,
            "object": "ecoes", "user": datos["eval_b"].id})
        assert r.status_code == 200

    # --- ECOE y usuarios ---
    def test_admin_no_crea_ecoe_en_otra_organizacion(self, datos):
        r = self._post(datos["admin_a"], "ecoes", {
            "name": f"X {datos['s']}", "organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}})
        assert r.status_code in (403, 404)
        from app.model.ECOE import ECOE

        assert ECOE.query.filter_by(name=f"X {datos['s']}").count() == 0

    def test_ecoe_denegada_no_deja_nada_pendiente(self, datos):
        from app.model.ECOE import ECOE

        r = self._post(datos["admin_a"], "ecoes", {
            "name": f"Denegada {datos['s']}",
            "organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}})
        assert r.status_code in (403, 404)
        assert ECOE.query.filter_by(name=f"Denegada {datos['s']}").count() == 0
        # la sesión sigue sana para la petición siguiente
        assert self.client.get(f"{API}/ecoes", headers=_auth(datos["admin_a"].email)).status_code == 200

    def test_admin_crea_ecoe_en_su_organizacion(self, datos):
        r = self._post(datos["admin_a"], "ecoes", {"name": f"Propia {datos['s']}"})
        assert r.status_code == 200

    def test_superadmin_crea_ecoe_en_otra_organizacion(self, datos):
        r = self._post(datos["superadmin"], "ecoes", {
            "name": f"Super {datos['s']}", "organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}})
        assert r.status_code == 200

    def test_admin_no_ve_ni_modifica_ecoe_ajena(self, datos):
        h = _auth(datos["admin_a"].email)
        url = f"{API}/ecoes/{datos['ecoe_b'].id}"
        assert self.client.get(url, headers=h).status_code in (403, 404)
        assert self.client.patch(url, json={"name": "cambiada"}, headers=h).status_code in (403, 404)

    def test_admin_no_lee_ni_modifica_usuario_ajeno(self, datos):
        h = _auth(datos["admin_a"].email)
        url = f"{API}/users/{datos['admin_b'].id}"
        assert self.client.get(url, headers=h).status_code in (403, 404)
        assert self.client.patch(url, json={"name": "x"}, headers=h).status_code in (403, 404)

    def test_admin_no_crea_usuario_en_otra_organizacion(self, datos):
        r = self._post(datos["admin_a"], "users", {
            "email": f"nuevo-{datos['s']}@test.es", "password": "abcdefgh1", "name": "N", "surname": "N",
            "organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}})
        assert r.status_code in (403, 404)

    def test_admin_crea_usuario_en_su_organizacion(self, datos):
        r = self._post(datos["admin_a"], "users", {
            "email": f"nuevo2-{datos['s']}@test.es", "password": "abcdefgh1", "name": "N", "surname": "N",
            "organization": {"$ref": f"{API}/organizations/{datos['org_a'].id}"}})
        assert r.status_code == 200

    def test_superadmin_crea_usuario_en_otra_organizacion(self, datos):
        r = self._post(datos["superadmin"], "users", {
            "email": f"nuevo3-{datos['s']}@test.es", "password": "abcdefgh1", "name": "N", "surname": "N",
            "organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}})
        assert r.status_code == 200

    def test_usuario_no_cambia_su_propia_organizacion(self, datos):
        u = datos["sin_roles"]
        r = self.client.patch(f"{API}/users/{u.id}", json={
            "organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}}, headers=_auth(u.email))
        assert r.status_code in (403, 404)
        _org_de_usuario_sigue(u.id, datos["org_a"].id)

    def test_admin_no_mueve_usuario_a_otra_organizacion(self, datos):
        r = self.client.patch(f"{API}/users/{datos['eval_a'].id}", json={
            "organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}},
            headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)
        _org_de_usuario_sigue(datos["eval_a"].id, datos["org_a"].id)

    def test_superadmin_cambia_organizacion_de_usuario(self, datos):
        r = self.client.patch(f"{API}/users/{datos['eval_a'].id}", json={
            "organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}},
            headers=_auth(datos["superadmin"].email))
        assert r.status_code == 200

    # --- hijos de ECOE ---
    def test_admin_no_crea_area_ni_estudiante_en_ecoe_ajena(self, datos):
        from app.model.Area import Area
        from app.model.Student import Student

        ref = {"$ref": f"{API}/ecoes/{datos['ecoe_b'].id}"}
        r = self._post(datos["admin_a"], "areas", {"name": "A", "code": "1", "ecoe": ref})
        assert r.status_code in (403, 404)
        r = self._post(datos["admin_a"], "students", {"name": "E", "surnames": "E", "dni": "1", "ecoe": ref})
        assert r.status_code in (403, 404)
        assert Area.query.filter_by(id_ecoe=datos["ecoe_b"].id).count() == 0
        assert Student.query.filter_by(id_ecoe=datos["ecoe_b"].id).count() == 0

    def test_admin_crea_area_en_su_ecoe(self, datos):
        ref = {"$ref": f"{API}/ecoes/{datos['ecoe_a'].id}"}
        r = self._post(datos["admin_a"], "areas", {"name": "A", "code": "1", "ecoe": ref})
        assert r.status_code == 200

    # --- trabajos ---
    def test_evaluador_no_lee_trabajo_ajeno(self, datos):
        h = _auth(datos["eval_a"].email)
        url = f"{API}/jobs/{datos['job_b'].id}"
        assert self.client.get(url, headers=h).status_code in (403, 404)
        assert self.client.get(url + "/download", headers=h).status_code in (403, 404)

    def test_admin_no_lee_trabajo_de_otra_organizacion(self, datos):
        r = self.client.get(f"{API}/jobs/{datos['job_b'].id}", headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)

    def test_propietario_y_otro_admin_de_la_organizacion_leen_trabajo(self, datos):
        url = f"{API}/jobs/{datos['job_a'].id}"
        assert self.client.get(url, headers=_auth(datos["admin_a"].email)).status_code == 200
        assert self.client.get(url, headers=_auth(datos["admin_a2"].email)).status_code == 200

    # --- respuestas ---
    def test_evaluador_sin_evaluate_no_recibe_respuestas(self, datos):
        from app.model import db
        from app.model.Area import Area
        from app.model.Question import Question
        from app.model.Student import Answer, Student
        from app.model.User import Permission

        e = datos["eval_a"]
        area = Area(id_ecoe=datos["ecoe_a"].id, name="A", code="1")
        alumno = Student(id_ecoe=datos["ecoe_a"].id, name="E", surnames="E", dni="1")
        db.session.add_all([area, alumno])
        db.session.flush()
        q = Question(id_area=area.id, id_station=datos["est_a"].id, order=1,
                     question_schema="{}", max_points=1)
        db.session.add(q)
        db.session.flush()
        db.session.add(Answer(id_station=datos["est_a"].id, id_student=alumno.id, id_question=q.id))
        db.session.add(Permission(id_user=e.id, name="read", id_object=datos["ecoe_a"].id, object="ecoes"))
        db.session.commit()
        r = self.client.get(f"{API}/answers", headers=_auth(e.email))
        assert r.status_code == 200 and r.json == []

    # --- cronómetro, exportación y clonado ---
    def test_evaluador_no_maneja_el_cronometro(self, datos):
        from app.model import db
        from app.model.User import Permission

        e = datos["eval_a"]
        db.session.add(Permission(id_user=e.id, name="read", id_object=datos["ecoe_a"].id, object="ecoes"))
        db.session.commit()
        h = _auth(e.email)
        for accion in ("start", "play", "pause", "abort", "load"):
            r = self.client.post(f"{API}/ecoes/{datos['ecoe_a'].id}/{accion}", headers=h)
            assert r.status_code == 403, accion
        r = self.client.post(f"{API}/ecoes/{datos['ecoe_a'].id}/loop", json={"loop": True}, headers=h)
        assert r.status_code == 403
        assert self.client.get(f"{API}/ecoes/{datos['ecoe_a'].id}/configuration", headers=h).status_code == 403

    def test_admin_no_maneja_el_cronometro_de_otra_organizacion(self, datos):
        h = _auth(datos["admin_a"].email)
        for accion in ("start", "play", "pause", "abort", "load"):
            r = self.client.post(f"{API}/ecoes/{datos['ecoe_b'].id}/{accion}", headers=h)
            assert r.status_code in (403, 404), accion

    def test_admin_no_exporta_ni_clona_ecoe_ajena(self, datos):
        h = _auth(datos["admin_a"].email)
        r = self.client.get(f"{API}/ecoes/{datos['ecoe_b'].id}/export", headers=h)
        assert r.status_code in (403, 404)
        r = self.client.post(f"{API}/ecoes/{datos['ecoe_b'].id}/clone", headers=h)
        assert r.status_code in (403, 404)

    def test_evaluador_no_juega_ni_pausa_rondas(self, datos):
        from app.model import db
        from app.model.Round import Round
        from app.model.User import Permission

        e = datos["eval_a"]
        ronda = Round(id_ecoe=datos["ecoe_a"].id, round_code="R1", description="r")
        db.session.add(ronda)
        db.session.add(Permission(id_user=e.id, name="read", id_object=datos["ecoe_a"].id, object="ecoes"))
        db.session.commit()
        for accion in ("play", "pause"):
            r = self.client.post(f"{API}/rounds/{ronda.id}/{accion}", headers=_auth(e.email))
            assert r.status_code == 403, accion

    # --- respuestas por estudiante ---
    def test_respuestas_de_estudiante_solo_de_estaciones_evaluables(self, datos):
        from app.model import db
        from app.model.Area import Area
        from app.model.Question import Question
        from app.model.Station import Station
        from app.model.Student import Answer, Student
        from app.model.User import Permission

        e = datos["eval_a"]
        est2 = Station(id_ecoe=datos["ecoe_a"].id, name=f"Est2 {datos['s']}", order=2,
                       id_manager=datos["admin_a"].id)
        area = Area(id_ecoe=datos["ecoe_a"].id, name="A", code="1")
        alumno = Student(id_ecoe=datos["ecoe_a"].id, name="E", surnames="E", dni="1")
        db.session.add_all([est2, area, alumno])
        db.session.flush()
        for est in (datos["est_a"], est2):
            q = Question(id_area=area.id, id_station=est.id, order=1, question_schema="{}", max_points=1)
            db.session.add(q)
            db.session.flush()
            db.session.add(Answer(id_station=est.id, id_student=alumno.id, id_question=q.id))
        db.session.add(Permission(id_user=e.id, name="read", id_object=datos["ecoe_a"].id, object="ecoes"))
        db.session.add(Permission(id_user=e.id, name="evaluate", id_object=datos["est_a"].id, object="stations"))
        db.session.commit()
        h = _auth(e.email)

        r = self.client.get(f"{API}/students/{alumno.id}/answers/all", headers=h)
        assert r.status_code == 200 and len(r.json) == 1
        r = self.client.get(f"{API}/students/{alumno.id}/answers/station/{datos['est_a'].id}", headers=h)
        assert r.status_code == 200 and len(r.json) == 1
        r = self.client.get(f"{API}/students/{alumno.id}/answers/station/{est2.id}", headers=h)
        assert r.status_code == 403
        # el administrador de la organización ve todas
        r = self.client.get(f"{API}/students/{alumno.id}/answers/all", headers=_auth(datos["admin_a"].email))
        assert r.status_code == 200 and len(r.json) == 2
        # y el de otra organización no accede
        r = self.client.get(f"{API}/students/{alumno.id}/answers/station/{est2.id}",
                            headers=_auth(datos["admin_b"].email))
        assert r.status_code in (403, 404)

    # --- usuarios superadministradores, relaciones y cambios de organización ---
    def _rol(self, user_id, nombre):
        from app.model.User import Role, RoleType

        return Role.query.filter_by(id_user=user_id, name=RoleType(nombre)).first()

    def test_admin_no_modifica_ni_borra_superadmin(self, datos):
        h = _auth(datos["admin_a"].email)
        url = f"{API}/users/{datos['superadmin'].id}"
        assert self.client.patch(url, json={"name": "Otro"}, headers=h).status_code == 403
        assert self.client.patch(url, json={"password": "hackeada123"}, headers=_auth(datos["admin_a"].email)).status_code == 403
        assert self.client.delete(url, headers=_auth(datos["admin_a"].email)).status_code == 403
        from app.model.User import User

        assert User.check_email_password(datos["superadmin"].email, "hackeada123") is None
        assert User.check_email_password(datos["superadmin"].email, PASSWORD) is not None

    def test_superadmin_modifica_superadmin_y_usuarios(self, datos):
        r = self.client.patch(f"{API}/users/{datos['superadmin'].id}", json={"name": "Super"},
                              headers=_auth(datos["superadmin"].email))
        assert r.status_code == 200
        r = self.client.patch(f"{API}/users/{datos['eval_b'].id}", json={"name": "Ev"},
                              headers=_auth(datos["superadmin"].email))
        assert r.status_code == 200

    def test_admin_no_concede_permiso_sobre_superadmin(self, datos):
        a = datos["admin_a"]
        r = self._post(a, "permissions", {"name": "manage", "object": "users",
                                          "id_object": datos["superadmin"].id, "user": a.id})
        assert r.status_code == 403

    def test_admin_no_cambia_roles_del_superadmin(self, datos):
        rol = self._rol(datos["superadmin"].id, "superadmin")
        r = self.client.patch(f"{API}/roles/{rol.id}", json={"user": {"$ref": f"{API}/users/{datos['admin_a'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)
        r = self.client.delete(f"{API}/roles/{rol.id}", headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)
        assert "superadmin" in _roles_de(datos["superadmin"].id)
        assert "superadmin" not in _roles_de(datos["admin_a"].id)

    def test_relaciones_de_usuario_no_permiten_mover_roles(self, datos):
        a, s = datos["admin_a"], datos["superadmin"]
        rol = self._rol(s.id, "superadmin")
        h = _auth(a.email)
        r = self.client.post(f"{API}/users/{a.id}/roles", json={"$ref": f"{API}/roles/{rol.id}"}, headers=h)
        assert r.status_code == 405  # la relación es de solo lectura
        r = self.client.delete(f"{API}/users/{s.id}/roles/{rol.id}", headers=_auth(a.email))
        assert r.status_code == 404  # la ruta ya no existe
        assert "superadmin" in _roles_de(s.id)
        assert "superadmin" not in _roles_de(a.id)

    def test_relacion_de_organizacion_no_mueve_usuarios(self, datos):
        u = datos["sin_roles"]
        r = self.client.post(f"{API}/organizations/{datos['org_b'].id}/users",
                             json={"$ref": f"{API}/users/{u.id}"}, headers=_auth(u.email))
        assert r.status_code in (403, 404)
        _org_de_usuario_sigue(u.id, datos["org_a"].id)

    def test_admin_no_cambia_organizacion_de_ecoe(self, datos):
        url = f"{API}/ecoes/{datos['ecoe_a'].id}"
        r = self.client.patch(url, json={"organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)
        from app.model import db
        from app.model.ECOE import ECOE

        db.session.expire_all()
        assert db.session.get(ECOE, datos["ecoe_a"].id).id_organization == datos["org_a"].id

    def test_admin_no_pone_coordinador_de_otra_organizacion(self, datos):
        r = self.client.patch(f"{API}/ecoes/{datos['ecoe_a'].id}",
                              json={"user": {"$ref": f"{API}/users/{datos['admin_b'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)

    def test_superadmin_cambia_organizacion_de_ecoe(self, datos):
        r = self.client.patch(f"{API}/ecoes/{datos['ecoe_a'].id}",
                              json={"organization": {"$ref": f"{API}/organizations/{datos['org_b'].id}"}},
                              headers=_auth(datos["superadmin"].email))
        assert r.status_code == 200

    def test_area_no_se_mueve_a_ecoe_ajena(self, datos):
        from app.model import db
        from app.model.Area import Area

        area = Area(id_ecoe=datos["ecoe_a"].id, name="A", code="1")
        db.session.add(area)
        db.session.commit()
        r = self.client.patch(f"{API}/areas/{area.id}",
                              json={"ecoe": {"$ref": f"{API}/ecoes/{datos['ecoe_b'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)
        db.session.expire_all()
        assert db.session.get(Area, area.id).id_ecoe == datos["ecoe_a"].id

    def test_rol_no_se_cambia_a_superadmin_ni_a_usuario_de_otra_organizacion(self, datos):
        from app.model.User import Role

        # `eval_a` ya tiene el rol `evaluator` desde el fixture
        rol = Role.query.filter_by(id_user=datos["eval_a"].id).first()
        h = _auth(datos["admin_a"].email)
        assert self.client.patch(f"{API}/roles/{rol.id}", json={"name": "superadmin"}, headers=h).status_code == 403
        r = self.client.patch(f"{API}/roles/{rol.id}",
                              json={"user": {"$ref": f"{API}/users/{datos['eval_b'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)

    def test_admin_no_borra_permiso_de_usuario_de_otra_organizacion(self, datos):
        from app.model import db
        from app.model.User import Permission

        p = Permission(id_user=datos["eval_b"].id, name="read", id_object=datos["ecoe_b"].id, object="ecoes")
        db.session.add(p)
        db.session.commit()
        r = self.client.delete(f"{API}/permissions/{p.id}", headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)
        assert db.session.get(Permission, p.id) is not None

    def test_admin_modifica_usuario_normal_y_gestiona_su_rol_administrator(self, datos):
        u = datos["sin_roles"]
        h = _auth(datos["admin_a"].email)
        assert self.client.patch(f"{API}/users/{u.id}", json={"name": "Nuevo"}, headers=h).status_code == 200
        r = self._post(datos["admin_a"], "roles", {"name": "administrator", "user": u.id})
        assert r.status_code == 200
        rol = self._rol(u.id, "administrator")
        r = self.client.delete(f"{API}/roles/{rol.id}", headers=_auth(datos["admin_a"].email))
        assert r.status_code == 204

    # --- cambio de padre hacia otra organización (permiso cruzado) ---
    def _cruzado(self, datos):
        """admin_a con `read` sobre ecoe_b y `evaluate` sobre est_b (solo lo da el superadmin)."""
        from app.model import db
        from app.model.User import Permission

        a = datos["admin_a"]
        db.session.add(Permission(id_user=a.id, name="read", id_object=datos["ecoe_b"].id, object="ecoes"))
        db.session.add(Permission(id_user=a.id, name="evaluate", id_object=datos["est_b"].id, object="stations"))
        db.session.commit()

    def _area(self, ecoe_id):
        from app.model import db
        from app.model.Area import Area

        area = Area(id_ecoe=ecoe_id, name="A", code="1")
        db.session.add(area)
        db.session.commit()
        return area

    def test_area_no_pasa_a_ecoe_de_otra_organizacion_con_permiso_cruzado(self, datos):
        from app.model import db
        from app.model.Area import Area

        self._cruzado(datos)
        area = self._area(datos["ecoe_a"].id)
        r = self.client.patch(f"{API}/areas/{area.id}",
                              json={"ecoe": {"$ref": f"{API}/ecoes/{datos['ecoe_b'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code == 403
        db.session.expire_all()
        assert db.session.get(Area, area.id).id_ecoe == datos["ecoe_a"].id

    def test_estacion_y_pregunta_no_pasan_a_otra_organizacion_con_permiso_cruzado(self, datos):
        from app.model import db
        from app.model.Question import Question
        from app.model.Station import Station

        self._cruzado(datos)
        r = self.client.patch(f"{API}/stations/{datos['est_a'].id}",
                              json={"ecoe": {"$ref": f"{API}/ecoes/{datos['ecoe_b'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code == 403
        area = self._area(datos["ecoe_a"].id)
        q = Question(id_area=area.id, id_station=datos["est_a"].id, order=1, question_schema="{}", max_points=1)
        db.session.add(q)
        db.session.commit()
        r = self.client.patch(f"{API}/questions/{q.id}",
                              json={"station": {"$ref": f"{API}/stations/{datos['est_b'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code == 403
        db.session.expire_all()
        assert db.session.get(Question, q.id).id_station == datos["est_a"].id
        assert db.session.get(Station, datos["est_a"].id).id_ecoe == datos["ecoe_a"].id

    def test_relacion_rw_no_mueve_areas_entre_organizaciones(self, datos):
        from app.model import db
        from app.model.Area import Area

        self._cruzado(datos)
        area_a = self._area(datos["ecoe_a"].id)
        area_b = self._area(datos["ecoe_b"].id)
        # área de B hacia la ECOE A
        r = self.client.post(f"{API}/ecoes/{datos['ecoe_a'].id}/areas",
                             json={"$ref": f"{API}/areas/{area_b.id}"}, headers=_auth(datos["admin_a"].email))
        assert r.status_code == 403
        # área de A hacia la ECOE B
        r = self.client.post(f"{API}/ecoes/{datos['ecoe_b'].id}/areas",
                             json={"$ref": f"{API}/areas/{area_a.id}"}, headers=_auth(datos["admin_a"].email))
        assert r.status_code == 403
        db.session.expire_all()
        assert db.session.get(Area, area_a.id).id_ecoe == datos["ecoe_a"].id
        assert db.session.get(Area, area_b.id).id_ecoe == datos["ecoe_b"].id

    def test_evaluador_guarda_respuestas_de_su_estacion(self, datos):
        from app.model import db
        from app.model.Question import Question
        from app.model.Student import Student
        from app.model.User import Permission

        e = datos["eval_a"]
        area = self._area(datos["ecoe_a"].id)
        alumno = Student(id_ecoe=datos["ecoe_a"].id, name="E", surnames="E", dni="1")
        q = Question(id_area=area.id, id_station=datos["est_a"].id, order=1, question_schema="{}", max_points=1)
        db.session.add_all([alumno, q])
        db.session.add(Permission(id_user=e.id, name="read", id_object=datos["ecoe_a"].id, object="ecoes"))
        db.session.add(Permission(id_user=e.id, name="evaluate", id_object=datos["est_a"].id, object="stations"))
        db.session.commit()
        r = self.client.post(f"{API}/answers", json={
            "station": {"$ref": f"{API}/stations/{datos['est_a'].id}"},
            "student": {"$ref": f"{API}/students/{alumno.id}"},
            "question": {"$ref": f"{API}/questions/{q.id}"},
            "answer_schema": "{}"}, headers=_auth(e.email))
        assert r.status_code == 200

    def test_admin_crea_area_estacion_y_pregunta_en_su_ecoe(self, datos):
        from app.model import db
        from app.model.Question import Block

        ecoe = {"$ref": f"{API}/ecoes/{datos['ecoe_a'].id}"}
        r = self._post(datos["admin_a"], "areas", {"name": "Nueva", "code": "9", "ecoe": ecoe})
        assert r.status_code == 200
        area_id = r.json["$id"] if "$id" in r.json else int(r.json["$uri"].rsplit("/", 1)[1])
        r = self._post(datos["admin_a"], "stations", {"name": f"Nueva {datos['s']}", "order": 2, "ecoe": ecoe})
        assert r.status_code == 200
        bloque = Block(id_station=datos["est_a"].id, name="B", order=1)
        db.session.add(bloque)
        db.session.commit()
        r = self._post(datos["admin_a"], "questions", {
            "area": {"$ref": f"{API}/areas/{area_id}"},
            "station": {"$ref": f"{API}/stations/{datos['est_a'].id}"},
            "block": {"$ref": f"{API}/blocks/{bloque.id}"},
            "order": 1, "question_schema": "{}", "max_points": 1})
        assert r.status_code == 200

    def test_ecoe_no_se_crea_con_coordinador_de_otra_organizacion(self, datos):
        r = self._post(datos["admin_a"], "ecoes", {
            "name": f"Coord {datos['s']}",
            "user": {"$ref": f"{API}/users/{datos['admin_b'].id}"}})
        assert r.status_code in (403, 404)

    # --- ToMany, integridad de respuestas y campos `user` ---
    def test_hijas_no_arrastran_estacion_de_otra_organizacion(self, datos):
        from app.model import db
        from app.model.Station import Station

        self._cruzado(datos)
        r = self.client.patch(f"{API}/stations/{datos['est_a'].id}",
                              json={"children_stations": [{"$ref": f"{API}/stations/{datos['est_b'].id}"}]},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code == 403
        db.session.expire_all()
        assert db.session.get(Station, datos["est_b"].id).id_parent_station is None

    def test_admin_pone_estaciones_hijas_en_su_ecoe(self, datos):
        from app.model import db
        from app.model.Station import Station

        hija = Station(id_ecoe=datos["ecoe_a"].id, name=f"Hija {datos['s']}", order=2,
                       id_manager=datos["admin_a"].id)
        db.session.add(hija)
        db.session.commit()
        r = self.client.patch(f"{API}/stations/{datos['est_a'].id}",
                              json={"children_stations": [{"$ref": f"{API}/stations/{hija.id}"}]},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code == 200
        db.session.expire_all()
        assert db.session.get(Station, hija.id).id_parent_station == datos["est_a"].id

    def _datos_respuesta(self, datos):
        from app.model import db
        from app.model.Question import Question
        from app.model.Station import Station
        from app.model.Student import Student
        from app.model.User import Permission

        e = datos["eval_a"]
        area = self._area(datos["ecoe_a"].id)
        est2 = Station(id_ecoe=datos["ecoe_a"].id, name=f"Est2 {datos['s']}", order=2,
                       id_manager=datos["admin_a"].id)
        alumno = Student(id_ecoe=datos["ecoe_a"].id, name="E", surnames="E", dni="1")
        db.session.add_all([est2, alumno])
        db.session.flush()
        q1 = Question(id_area=area.id, id_station=datos["est_a"].id, order=1, question_schema="{}", max_points=1)
        q2 = Question(id_area=area.id, id_station=est2.id, order=1, question_schema="{}", max_points=1)
        db.session.add_all([q1, q2])
        db.session.add(Permission(id_user=e.id, name="read", id_object=datos["ecoe_a"].id, object="ecoes"))
        db.session.add(Permission(id_user=e.id, name="evaluate", id_object=datos["est_a"].id, object="stations"))
        db.session.commit()
        return est2, alumno, q1, q2

    def _respuesta(self, who, station, alumno, question):
        return self.client.post(f"{API}/answers", json={
            "station": {"$ref": f"{API}/stations/{station.id}"},
            "student": {"$ref": f"{API}/students/{alumno.id}"},
            "question": {"$ref": f"{API}/questions/{question.id}"},
            "answer_schema": "{}"}, headers=_auth(who.email))

    def test_respuesta_con_pregunta_de_otra_estacion_se_rechaza(self, datos):
        from app.model.Student import Answer

        est2, alumno, q1, q2 = self._datos_respuesta(datos)
        r = self._respuesta(datos["eval_a"], datos["est_a"], alumno, q2)
        assert r.status_code == 400
        assert Answer.query.filter_by(id_student=alumno.id).count() == 0

    def test_respuesta_sobre_estacion_sin_evaluate_es_403(self, datos):
        est2, alumno, q1, q2 = self._datos_respuesta(datos)
        assert self._respuesta(datos["eval_a"], est2, alumno, q2).status_code == 403

    def test_respuesta_correcta_del_evaluador(self, datos):
        est2, alumno, q1, q2 = self._datos_respuesta(datos)
        assert self._respuesta(datos["eval_a"], datos["est_a"], alumno, q1).status_code == 200

    def test_estacion_no_admite_gestor_de_otra_organizacion(self, datos):
        r = self.client.patch(f"{API}/stations/{datos['est_a'].id}",
                              json={"user": {"$ref": f"{API}/users/{datos['admin_b'].id}"}},
                              headers=_auth(datos["admin_a"].email))
        assert r.status_code in (403, 404)
        r = self._post(datos["admin_a"], "stations", {
            "name": f"Gestor {datos['s']}", "order": 2,
            "ecoe": {"$ref": f"{API}/ecoes/{datos['ecoe_a'].id}"},
            "user": {"$ref": f"{API}/users/{datos['admin_b'].id}"}})
        assert r.status_code in (403, 404)
