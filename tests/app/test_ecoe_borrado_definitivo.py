import base64
import logging
import os
import uuid

import pytest
from sqlalchemy import or_

PASSWORD = "1234567890"
API = "/backend/api/v1"


def _auth(email):
    # El contexto de app es de sesión: la identidad de Flask-Principal queda en `g`.
    from flask import g

    for clave in ("_login_user", "identity"):
        g.pop(clave, None)
    token = base64.b64encode(f"{email}:{PASSWORD}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.fixture(autouse=True)
def limpiar_g():
    from flask import g

    def _limpiar():
        for clave in ("_login_user", "identity"):
            g.pop(clave, None)

    _limpiar()
    yield
    _limpiar()


def _org(nombre):
    from app.model import db
    from app.model.Organization import Organization

    org = Organization(name=nombre)
    db.session.add(org)
    db.session.flush()
    return org


def _user(org, email, roles=(), **extra):
    from app.model import db
    from app.model.User import Role, User

    user = User()
    user.id_organization = org.id
    user.email = email
    user.password = "x"
    user.name = "T"
    user.surname = "T"
    for clave, valor in extra.items():
        setattr(user, clave, valor)
    db.session.add(user)
    db.session.flush()
    user.encode_password(PASSWORD)
    for rol in roles:
        db.session.add(Role(id_user=user.id, name=rol))
    db.session.flush()
    return user


def _ecoe_completa(org, coordinador, nombre, estado="ARCHIVED", token=None):
    """ECOE con filas en todas las tablas que cuelgan de ella. Devuelve sus ids por tabla."""
    import datetime
    from decimal import Decimal

    from app.model import db
    from app.model.Area import Area
    from app.model.ECOE import ECOE, ECOEstatus
    from app.model.Event import Event
    from app.model.Job import Job
    from app.model.Planner import Planner
    from app.model.Question import Block, Question
    from app.model.ReportTemplate import ReportTemplate
    from app.model.Round import Round
    from app.model.Schedule import Schedule
    from app.model.Shift import Shift
    from app.model.Stage import Stage
    from app.model.Station import Station
    from app.model.Student import Answer, Student
    from app.model.User import Permission, RoleType

    ecoe = ECOE(name=nombre, id_organization=org.id, id_coordinator=coordinador.id,
                status=ECOEstatus(estado), chrono_token=token)
    db.session.add(ecoe)
    db.session.flush()
    e = ecoe.id
    sufijo = uuid.uuid4().hex[:8]

    area = Area(id_ecoe=e, name="A", code="1")
    stage = Stage(id_ecoe=e, duration=60, order=1, name="S")
    padre = Station(id_ecoe=e, name="P", order=1, id_manager=coordinador.id)
    shift = Shift(id_ecoe=e, shift_code="T1", time_start=datetime.datetime(2030, 1, 1, 9, 0))
    ronda = Round(id_ecoe=e, round_code="R1", description="R1")
    db.session.add_all([area, stage, padre, shift, ronda])
    db.session.flush()
    hija = Station(id_ecoe=e, name="H", order=2, id_manager=coordinador.id, id_parent_station=padre.id)
    nieta = Station(id_ecoe=e, name="N", order=3, id_manager=coordinador.id)
    db.session.add_all([hija, nieta])
    db.session.flush()
    nieta.id_parent_station = hija.id
    bloque = Block(id_station=padre.id, name="B", order=1)
    planner = Planner(id_shift=shift.id, id_round=ronda.id)
    db.session.add_all([bloque, planner])
    db.session.flush()
    pregunta = Question(id_area=area.id, id_station=padre.id, order=1, id_block=bloque.id,
                        question_schema="{}", max_points=Decimal("1.00"))
    estudiante = Student(id_ecoe=e, id_planner=planner.id, name="E", surnames="S" + sufijo, dni="1")
    schedule = Schedule(id_ecoe=e, id_stage=stage.id, id_station=padre.id)
    db.session.add_all([pregunta, estudiante, schedule, ReportTemplate(id_ecoe=e, html="<p/>")])
    db.session.flush()
    evento = Event(time=1, id_schedule=schedule.id)
    respuesta = Answer(id_station=padre.id, id_student=estudiante.id, id_question=pregunta.id,
                       answer_schema="{}", points=Decimal("1.00"))
    evaluador = _user(org, f"eval-{sufijo}@test.es", roles=[RoleType.EVAL])
    perm_ecoe = Permission(id_user=evaluador.id, name="read", id_object=e, object="ecoes")
    perm_est = Permission(id_user=evaluador.id, name="evaluate", id_object=hija.id, object="stations")
    job_informes = Job(id=f"jr-{sufijo}", name=f"app.jobs.statistics.generate_reports(id_ecoe={e})",
                       description="r", user_id=coordinador.id, complete=True, file=f"grades-ecoe{e}.zip")
    job_csv = Job(id=f"jc-{sufijo}", name=f"app.jobs.statistics.get_ecoe_data_csv(ecoe_id={e})",
                  description="c", user_id=coordinador.id, complete=True, file=f"ecoe_{e}_data.csv")
    job_open = Job(id=f"jo-{sufijo}", name=f"app.jobs.ecoe.export_data(id_ecoe={e})",
                   description="o", user_id=coordinador.id, complete=True, file=f"opendata_{e}.zip")
    db.session.add_all([evento, respuesta, perm_ecoe, perm_est, job_informes, job_csv, job_open])
    db.session.flush()
    ecoe.id_job_reports = job_informes.id
    ecoe.id_job_csv = job_csv.id
    db.session.commit()
    return {
        "ecoe": [e], "area": [area.id], "stage": [stage.id], "station": [padre.id, hija.id, nieta.id],
        "shift": [shift.id], "round": [ronda.id], "block": [bloque.id], "planner": [planner.id],
        "question": [pregunta.id], "student": [estudiante.id], "schedule": [schedule.id],
        "event": [evento.id], "answer": [respuesta.id], "permission": [perm_ecoe.id, perm_est.id],
        "job": [job_informes.id, job_csv.id, job_open.id], "report_template": [
            r.id for r in ReportTemplate.query.filter_by(id_ecoe=e)],
        "_ecoe_id": e,
    }


def _filas(ids):
    """Nº de filas que quedan de esos ids, por tabla."""
    from app.model import db

    db.session.expire_all()
    tablas = db.metadata.tables
    resto = {}
    for tabla, valores in ids.items():
        if tabla.startswith("_") or not valores:
            continue
        t = tablas[tabla]
        n = db.session.execute(t.select().where(t.c.id.in_(valores))).fetchall()
        if n:
            resto[tabla] = len(n)
    return resto


def _barrido(ids):
    """Filas que cuelgan de la ECOE en CUALQUIER tabla: por ``id_ecoe`` y por clave foránea a las filas borradas."""
    from app.model import db

    db.session.expire_all()
    e = ids["_ecoe_id"]
    restos = {}
    for t in db.metadata.sorted_tables:
        condiciones = []
        if "id_ecoe" in t.c:
            condiciones.append(t.c.id_ecoe == e)
        for fk in t.foreign_keys:
            borradas = ids.get(fk.column.table.name)
            if borradas and fk.column.name == "id":
                condiciones.append(fk.parent.in_(borradas))
        if t.name == "permission":
            condiciones.append((t.c.object == "ecoes") & (t.c.id_object == e))
            condiciones.append((t.c.object == "stations") & t.c.id_object.in_(ids["station"]))
        if not condiciones:
            continue
        n = db.session.execute(t.select().where(or_(*condiciones))).fetchall()
        if n:
            restos[t.name] = len(n)
    return restos


def _total(ids):
    return sum(len(v) for k, v in ids.items() if not k.startswith("_"))


@pytest.fixture
def archivo(app, tmp_path):
    previo = app.config.get("DEFAULT_ARCHIVE_ROUTE")
    app.config["DEFAULT_ARCHIVE_ROUTE"] = str(tmp_path)
    yield tmp_path
    app.config["DEFAULT_ARCHIVE_ROUTE"] = previo


@pytest.fixture
def chrono(monkeypatch):
    """Sustituye delete_config: cuenta las llamadas; `fallo` hace que lance."""
    from app.model.ECOE import ECOE

    estado = {"llamadas": [], "fallo": None}

    def falso(self):
        estado["llamadas"].append((self.id, self.chrono_token))
        if estado["fallo"]:
            raise estado["fallo"]

    monkeypatch.setattr(ECOE, "delete_config", falso)
    return estado


@pytest.fixture
def datos(app, archivo, chrono):
    from app.model import db
    from app.model.User import RoleType

    s = uuid.uuid4().hex[:8]
    org_a = _org(f"Org A {s}")
    org_b = _org(f"Org B {s}")
    admin_a = _user(org_a, f"admin-a-{s}@test.es", roles=[RoleType.ADMIN])
    admin_b = _user(org_b, f"admin-b-{s}@test.es", roles=[RoleType.ADMIN])
    superadmin = _user(org_a, f"super-{s}@test.es", roles=[RoleType.SUPERADMIN])
    marca = _user(org_b, f"marca-{s}@test.es", is_superadmin=True)
    evaluador = _user(org_a, f"evaluador-{s}@test.es", roles=[RoleType.EVAL])
    coordinador = _user(org_a, f"coord-{s}@test.es", roles=[RoleType.USER])
    db.session.commit()
    yield {
        "s": s, "org_a": org_a, "org_b": org_b, "admin_a": admin_a, "admin_b": admin_b,
        "superadmin": superadmin, "marca": marca, "evaluador": evaluador, "coordinador": coordinador,
    }
    _limpiar_datos([org_a.id, org_b.id])


def _limpiar_datos(ids_org):
    """Quita lo que crea el test: los listados paginados de otros tests no deben llenarse de restos."""
    from app.model import db
    from app.model.ECOE import ECOE
    from app.model.Job import Job
    from app.model.Organization import Organization
    from app.model.User import Permission, Role, User
    from app.shared import borrado_ecoe

    db.session.rollback()
    # Para poder borrarlas con el borrado real: archivadas y sin trabajos en curso.
    ECOE.query.filter(ECOE.id_organization.in_(ids_org)).update({"status": "ARCHIVED"}, synchronize_session=False)
    ids_u = [u.id for u in User.query.filter(User.id_organization.in_(ids_org))]
    Job.query.filter(Job.user_id.in_(ids_u)).update({"complete": True}, synchronize_session=False)
    db.session.commit()
    for ecoe in ECOE.query.filter(ECOE.id_organization.in_(ids_org)).all():
        borrado_ecoe.borrar_ecoe(ecoe, User.query.filter(User.id_organization.in_(ids_org)).first())
    ids_user = [u.id for u in User.query.filter(User.id_organization.in_(ids_org))]
    Job.query.filter(Job.user_id.in_(ids_user)).delete(synchronize_session=False)
    Permission.query.filter(Permission.id_user.in_(ids_user)).delete(synchronize_session=False)
    Role.query.filter(Role.id_user.in_(ids_user)).delete(synchronize_session=False)
    User.query.filter(User.id.in_(ids_user)).delete(synchronize_session=False)
    Organization.query.filter(Organization.id.in_(ids_org)).delete(synchronize_session=False)
    db.session.commit()


def _borrar(app, usuario, ecoe_id):
    return app.test_client().delete(f"{API}/ecoes/archive/{ecoe_id}", headers=_auth(usuario.email))


def _id_ecoe(ids):
    return ids["_ecoe_id"]


def test_borrado_completo_y_vecina_intacta(app, datos):
    d = datos
    ids = _ecoe_completa(d["org_a"], d["coordinador"], f"Borrar {d['s']}")
    vecina = _ecoe_completa(d["org_a"], d["coordinador"], f"Vecina {d['s']}")
    otra_org = _ecoe_completa(d["org_b"], d["admin_b"], f"OtraOrg {d['s']}")
    assert _filas(ids) and _total(ids) == sum(_filas(ids).values())

    resp = _borrar(app, d["admin_a"], _id_ecoe(ids))

    assert resp.status_code == 204, resp.get_data(as_text=True)
    assert resp.get_data() == b""
    assert _filas(ids) == {}
    assert _barrido(ids) == {}
    assert _barrido(vecina) != {}  # el barrido sí ve las filas de la vecina: no es vacuo
    assert sum(_filas(vecina).values()) == _total(vecina)
    assert sum(_filas(otra_org).values()) == _total(otra_org)


@pytest.mark.parametrize("quien", ["superadmin", "marca", "admin_a"])
def test_pueden_borrar(app, datos, quien):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Perm {datos['s']}")

    resp = _borrar(app, datos[quien], _id_ecoe(ids))

    assert resp.status_code == 204, resp.get_data(as_text=True)
    assert _filas(ids) == {}


@pytest.mark.parametrize("quien", ["admin_b", "evaluador", "coordinador"])
def test_no_pueden_borrar(app, datos, quien):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Prohibido {datos['s']}")

    resp = _borrar(app, datos[quien], _id_ecoe(ids))

    assert resp.status_code == 403, resp.get_data(as_text=True)
    assert sum(_filas(ids).values()) == _total(ids)


@pytest.mark.parametrize("estado", ["DRAFT", "PUBLISHED"])
def test_activa_da_409(app, datos, estado):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Activa {datos['s']}", estado=estado)

    resp = _borrar(app, datos["admin_a"], _id_ecoe(ids))

    assert resp.status_code == 409
    assert resp.get_json()["message"] == "Solo se puede borrar una ECOE archivada"
    assert sum(_filas(ids).values()) == _total(ids)


@pytest.mark.parametrize("patron", [
    "app.jobs.statistics.generate_reports(id_ecoe={e})",
    "app.jobs.statistics.get_ecoe_data_csv(ecoe_id={e})",
    "app.jobs.ecoe.export_data(id_ecoe={e})",
])
def test_trabajo_en_curso_da_409(app, datos, patron):
    from app.model import db
    from app.model.Job import Job

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Trabajo {datos['s']}")
    e = _id_ecoe(ids)
    db.session.add(Job(id=f"en-curso-{uuid.uuid4().hex[:8]}", name=patron.format(e=e), description="x",
                       user_id=datos["coordinador"].id, complete=False))
    db.session.commit()

    resp = _borrar(app, datos["admin_a"], e)

    assert resp.status_code == 409
    assert resp.get_json()["message"] == "La ECOE tiene un trabajo en curso; espera a que termine"
    assert sum(_filas(ids).values()) == _total(ids)


def _job_con_edad(datos, e, horas, complete=False):
    """Trabajo de la ECOE creado hace ``horas`` (hora de la base, como ``created``); ``None`` = ``created`` nulo."""
    from sqlalchemy import func, text

    from app.model import db
    from app.model.Job import Job

    jid = f"edad-{uuid.uuid4().hex[:8]}"
    db.session.add(Job(id=jid, name=f"app.jobs.ecoe.export_data(id_ecoe={e})", description="x",
                       user_id=datos["coordinador"].id, complete=complete, file=f"{jid}.zip"))
    db.session.commit()
    creado = None if horas is None else func.timestampadd(text("HOUR"), -horas, func.now())
    Job.query.filter(Job.id == jid).update({"created": creado}, synchronize_session=False)
    db.session.commit()
    return jid


def test_trabajo_muerto_de_25_horas_no_bloquea_y_se_borra(app, datos, archivo):
    from app.model import db
    from app.model.Job import Job

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Muerto {datos['s']}")
    e = _id_ecoe(ids)
    jid = _job_con_edad(datos, e, 25)
    (archivo / f"{jid}.zip").write_text("zip")

    assert _borrar(app, datos["admin_a"], e).status_code == 204

    db.session.rollback()
    assert Job.query.filter(Job.id == jid).count() == 0
    assert not (archivo / f"{jid}.zip").exists()


def test_trabajo_de_23_horas_sigue_bloqueando(app, datos):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Vivo {datos['s']}")
    e = _id_ecoe(ids)
    _job_con_edad(datos, e, 23)

    resp = _borrar(app, datos["admin_a"], e)

    assert resp.status_code == 409
    assert resp.get_json()["message"] == "La ECOE tiene un trabajo en curso; espera a que termine"


def test_trabajo_con_created_nulo_se_da_por_muerto(app, datos):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Nulo {datos['s']}")
    e = _id_ecoe(ids)
    _job_con_edad(datos, e, None)

    assert _borrar(app, datos["admin_a"], e).status_code == 204


def test_umbral_configurable(app, datos):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Umbral {datos['s']}")
    e = _id_ecoe(ids)
    _job_con_edad(datos, e, 3)
    previo = app.config.get("JOB_TIMEOUT_HOURS")
    try:
        app.config["JOB_TIMEOUT_HOURS"] = 24
        assert _borrar(app, datos["admin_a"], e).status_code == 409
        app.config["JOB_TIMEOUT_HOURS"] = 2
        assert _borrar(app, datos["admin_a"], e).status_code == 204
    finally:
        app.config["JOB_TIMEOUT_HOURS"] = previo


def test_umbral_por_variable_de_entorno():
    import importlib

    import configs

    previo = os.environ.get("OPENECOE_JOB_TIMEOUT_HOURS")
    try:
        os.environ["OPENECOE_JOB_TIMEOUT_HOURS"] = "6"
        assert importlib.reload(configs).BaseConfig.JOB_TIMEOUT_HOURS == 6
    finally:
        if previo is None:
            os.environ.pop("OPENECOE_JOB_TIMEOUT_HOURS", None)
        else:
            os.environ["OPENECOE_JOB_TIMEOUT_HOURS"] = previo
        importlib.reload(configs)


def test_log_indica_trabajos_muertos_descartados(app, datos, caplog):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"LogMuertos {datos['s']}")
    e = _id_ecoe(ids)
    _job_con_edad(datos, e, 30)
    _job_con_edad(datos, e, None)
    _job_con_edad(datos, e, 30, complete=True)

    with caplog.at_level(logging.INFO, logger="app.shared.borrado_ecoe"):
        assert _borrar(app, datos["admin_a"], e).status_code == 204

    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert any("trabajos muertos descartados: 2" in m for m in infos), infos


def test_trabajo_en_curso_de_otra_ecoe_no_bloquea(app, datos):
    from app.model import db
    from app.model.Job import Job

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Libre {datos['s']}")
    e = _id_ecoe(ids)
    # El id 10x+... no debe confundirse con otro que empiece igual
    db.session.add(Job(id=f"otro-{uuid.uuid4().hex[:8]}", name=f"app.jobs.ecoe.export_data(id_ecoe={e}0)",
                       description="x", user_id=datos["coordinador"].id, complete=False))
    db.session.commit()

    assert _borrar(app, datos["admin_a"], e).status_code == 204


def test_no_existe_da_404(app, datos):
    resp = _borrar(app, datos["admin_a"], 99999999)

    assert resp.status_code == 404


def test_archivar_sigue_archivando(app, datos):
    from app.model import db
    from app.model.ECOE import ECOE

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Archivar {datos['s']}", estado="DRAFT")
    e = _id_ecoe(ids)

    resp = app.test_client().delete(f"{API}/ecoes/{e}", headers=_auth(datos["admin_a"].email))

    assert resp.status_code == 204
    db.session.expire_all()
    assert ECOE.query.get(e).status.value == "ARCHIVED"


def test_nombre_reutilizable(app, datos):
    from app.model import db
    from app.model.ECOE import ECOE

    nombre = f"Reutilizar {datos['s']}"
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], nombre)
    assert ECOE.name_exists(nombre, datos["org_a"].id)

    assert _borrar(app, datos["admin_a"], _id_ecoe(ids)).status_code == 204

    db.session.expire_all()
    assert not ECOE.name_exists(nombre, datos["org_a"].id)
    resp = app.test_client().post(f"{API}/ecoes", json={"name": nombre}, headers=_auth(datos["admin_a"].email))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def test_borra_ficheros(app, datos, archivo):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Ficheros {datos['s']}")
    e = _id_ecoe(ids)
    propios = [f"grades-ecoe{e}.zip", f"ecoe_{e}_data.csv", f"opendata_{e}.zip", f"opendata_{e}.csv"]
    for nombre in propios:
        (archivo / nombre).write_text("x")
    (archivo / f"ecoe-{e}").mkdir()
    (archivo / f"ecoe-{e}" / "grades-x.pdf").write_text("x")
    ajeno = archivo / "grades-ecoe1.zip"
    ajeno.write_text("x")
    otro_csv = archivo / "opendata_otra.csv"
    otro_csv.write_text("x")

    resp = _borrar(app, datos["admin_a"], e)

    assert resp.status_code == 204
    assert sorted(os.listdir(archivo)) == ["grades-ecoe1.zip", "opendata_otra.csv"]


def test_fichero_que_no_existe_no_es_error(app, datos, archivo, caplog):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"SinFicheros {datos['s']}")

    with caplog.at_level(logging.INFO, logger="app.shared.borrado_ecoe"):
        assert _borrar(app, datos["admin_a"], _id_ecoe(ids)).status_code == 204
    assert os.listdir(archivo) == []
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_fallo_al_borrar_ficheros_no_deshace_y_va_a_warning(app, datos, archivo, monkeypatch, caplog):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"FalloFichero {datos['s']}")
    e = _id_ecoe(ids)
    for nombre in (f"grades-ecoe{e}.zip", f"ecoe_{e}_data.csv", f"opendata_{e}.zip", f"opendata_{e}.csv"):
        (archivo / nombre).write_text("x")
    llamadas = []

    def falla(ruta, *a, **k):
        llamadas.append(ruta)
        raise PermissionError("disco")

    with monkeypatch.context() as m:
        m.setattr(os, "remove", falla)
        with caplog.at_level(logging.INFO, logger="app.shared.borrado_ecoe"):
            resp = _borrar(app, datos["admin_a"], e)

    assert resp.status_code == 204
    assert _filas(ids) == {}
    avisos = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    # un aviso por cada fichero que no se pudo borrar, incluidos los de los trabajos
    assert len(llamadas) >= 4
    assert any(f"opendata_{e}.zip" in m for m in avisos) and any(f"grades-ecoe{e}.zip" in m for m in avisos)


def test_no_borra_fuera_del_directorio_de_archivo(app, datos, archivo, caplog):
    from app.model import db
    from app.model.Job import Job

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Fuera {datos['s']}")
    fuera = archivo.parent / f"fuera-{datos['s']}.txt"
    fuera.write_text("x")
    db.session.get(Job, ids["job"][0]).file = f"../{fuera.name}"
    db.session.commit()
    try:
        with caplog.at_level(logging.INFO, logger="app.shared.borrado_ecoe"):
            resp = _borrar(app, datos["admin_a"], _id_ecoe(ids))

        assert resp.status_code == 204
        assert fuera.exists()
        assert any(r.levelno == logging.WARNING and fuera.name in r.getMessage() for r in caplog.records)
    finally:
        fuera.unlink()


def test_cronometro_se_pide_borrar(app, datos, chrono):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Crono {datos['s']}", token="tok")
    e = _id_ecoe(ids)

    assert _borrar(app, datos["admin_a"], e).status_code == 204
    assert chrono["llamadas"] == [(e, "tok")]


def test_fallo_del_cronometro_no_deshace(app, datos, chrono, caplog):
    from app.model.ECOE import ChronoTimeout

    chrono["fallo"] = ChronoTimeout(url="http://chrono")
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"CronoFalla {datos['s']}", token="tok")
    e = _id_ecoe(ids)

    with caplog.at_level(logging.INFO, logger="app.shared.borrado_ecoe"):
        resp = _borrar(app, datos["admin_a"], e)

    assert resp.status_code == 204
    assert chrono["llamadas"] == [(e, "tok")]
    assert _filas(ids) == {}
    avisos = [r for r in caplog.records if r.levelno == logging.WARNING and str(e) in r.getMessage()]
    assert avisos


def test_log_info_con_ecoe_organizacion_y_usuario(app, datos, caplog):
    nombre = f"Log {datos['s']}"
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], nombre)
    e = _id_ecoe(ids)
    admin = datos["admin_a"]

    with caplog.at_level(logging.INFO, logger="app.shared.borrado_ecoe"):
        assert _borrar(app, admin, e).status_code == 204

    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert any(
        str(e) in m and nombre in m and str(datos["org_a"].id) in m and str(admin.id) in m and admin.email in m
        for m in infos
    ), infos


def test_todo_o_nada_si_algo_falla(app, datos, monkeypatch, chrono):
    from app.model import db
    from app.model.ECOE import ECOE
    from app.shared import borrado_ecoe

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"TodoNada {datos['s']}", token="tok")

    def falla(id_ecoe):
        raise RuntimeError("fallo a mitad")

    # `monkeypatch` es el mismo que usa `chrono` (que `datos` necesita): su teardown corre después de la limpieza de
    # `datos`. Un contexto propio devuelve `_borrar_estaciones` al salir sin deshacer el parche del cronómetro.
    with monkeypatch.context() as m:
        m.setattr(borrado_ecoe, "_borrar_estaciones", falla)
        resp = _borrar(app, datos["admin_a"], _id_ecoe(ids))

    assert resp.status_code == 500
    assert sum(_filas(ids).values()) == _total(ids)
    assert chrono["llamadas"] == []
    assert ECOE.query.get(_id_ecoe(ids)).status.value == "ARCHIVED"


def test_carrera_estado_cambia_tras_la_comprobacion_da_409(app, datos, monkeypatch):
    """La ECOE se restaura justo después de comprobar que estaba archivada: el DELETE final lo detecta."""
    from app.model import db
    from app.model.ECOE import ECOE
    from app.shared import borrado_ecoe

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Carrera {datos['s']}")
    e = _id_ecoe(ids)

    def comprobacion_con_restauracion(ecoe):
        db.session.execute(ECOE.__table__.update().where(ECOE.id == e).values(status="DRAFT"))

    with monkeypatch.context() as m:
        m.setattr(borrado_ecoe, "_comprobar_borrable", comprobacion_con_restauracion)
        resp = _borrar(app, datos["admin_a"], e)

    assert resp.status_code == 409
    assert resp.get_json()["message"] == "Solo se puede borrar una ECOE archivada"
    db.session.expire_all()
    # nada borrado (la ECOE sigue y sus hijas también); el UPDATE de la simulación también se deshizo
    assert sum(_filas(ids).values()) == _total(ids)
    assert ECOE.query.get(e).status.value == "ARCHIVED"


def test_restaurada_antes_del_bloqueo_da_409(app, datos, monkeypatch):
    """Otra petición restaura la ECOE entre la comprobación de la ruta y el bloqueo: se relee con la fila bloqueada."""
    from app.model import db
    from app.model.ECOE import ECOE
    from app.shared import borrado_ecoe

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Restaurada {datos['s']}")
    e = _id_ecoe(ids)
    original = borrado_ecoe._bloquear_ecoe

    def restaurar_y_bloquear(id_ecoe):
        with db.engine.begin() as conn:
            conn.execute(ECOE.__table__.update().where(ECOE.id == e).values(status="DRAFT"))
        return original(id_ecoe)

    with monkeypatch.context() as m:
        m.setattr(borrado_ecoe, "_bloquear_ecoe", restaurar_y_bloquear)
        resp = _borrar(app, datos["admin_a"], e)

    assert resp.status_code == 409
    assert resp.get_json()["message"] == "Solo se puede borrar una ECOE archivada"
    assert sum(_filas(ids).values()) == _total(ids)


def test_no_borra_trabajos_enlazados_por_otras(app, datos):
    from app.model import db
    from app.model.ECOE import ECOE
    from app.model.Job import Job
    from app.model.Organization import Organization

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Jobs {datos['s']}")
    e = _id_ecoe(ids)
    otra = _ecoe_completa(datos["org_a"], datos["coordinador"], f"JobsOtra {datos['s']}")
    u = datos["coordinador"].id
    s = datos["s"]
    ajenos = [
        # enlazados por otra ECOE (reports y csv) y por una organización
        Job(id=f"ar-{s}", name="x", description="x", user_id=u, complete=True),
        Job(id=f"ac-{s}", name="x", description="x", user_id=u, complete=True),
        Job(id=f"ao-{s}", name="x", description="x", user_id=u, complete=True),
        # nombre con el id como prefijo del de otra ECOE, y con ``_`` donde el nuestro lleva otro carácter
        Job(id=f"ap-{s}", name=f"app.jobs.ecoe.export_data(id_ecoe={e}0)", description="x", user_id=u, complete=False),
        Job(id=f"ax-{s}", name=f"app.jobs.ecoe.exportXdata(id_ecoe={e})", description="x", user_id=u, complete=False),
        Job(id=f"ay-{s}", name=f"app.jobs.statistics.get_ecoe_data_csv(ecoe_id=1{e})", description="x", user_id=u, complete=True),
    ]
    db.session.add_all(ajenos)
    db.session.flush()
    # La ECOE borrada también enlaza el de la otra ECOE: no debe llevárselo
    ECOE.query.get(e).id_job_reports = f"ar-{s}"
    ECOE.query.get(otra["_ecoe_id"]).id_job_reports = f"ar-{s}"
    ECOE.query.get(otra["_ecoe_id"]).id_job_csv = f"ac-{s}"
    db.session.query(Organization).filter_by(id=datos["org_a"].id).update({"id_job_csv": f"ao-{s}"})
    db.session.commit()

    assert _borrar(app, datos["admin_a"], e).status_code == 204

    db.session.expire_all()
    for j in ajenos:
        assert db.session.get(Job, j.id) is not None, j.id
    # los propios sí se han ido
    assert Job.query.filter(Job.id.in_(ids["job"])).count() == 0
    db.session.query(Organization).filter_by(id=datos["org_a"].id).update({"id_job_csv": None})
    db.session.commit()


def test_estaciones_con_ciclo_se_borran(app, datos):
    from app.model import db
    from app.model.Station import Station

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Ciclo {datos['s']}")
    padre, hija, nieta = ids["station"]
    db.session.get(Station, padre).id_parent_station = nieta  # padre -> nieta -> hija -> padre
    db.session.commit()

    resp = _borrar(app, datos["admin_a"], _id_ecoe(ids))

    assert resp.status_code == 204, resp.get_data(as_text=True)
    assert _filas(ids) == {}


# --- exportar archivada ---

def _exportar(app, usuario, ecoe_id, ruta="archive/%d/export"):
    return app.test_client().get(f"{API}/ecoes/{ruta % ecoe_id}", headers=_auth(usuario.email))


def test_exportar_archivada_mismo_formato_que_activa(app, datos):
    from app.model import db
    from app.model.ECOE import ECOE, ECOEstatus

    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"Exportar {datos['s']}")
    e = _id_ecoe(ids)

    resp = _exportar(app, datos["admin_a"], e)

    assert resp.status_code == 200, resp.get_data(as_text=True)
    archivada = resp.get_json()
    assert set(archivada) == {"areas", "stations", "shifts", "rounds", "stages"}
    assert len(archivada["stations"]) == 1 and len(archivada["areas"]) == 1

    # Activa: la ruta de siempre da lo mismo y la de archivadas da 404
    ECOE.query.get(e).status = ECOEstatus.DRAFT
    db.session.commit()
    activa = _exportar(app, datos["superadmin"], e, ruta="%d/export")
    assert activa.status_code == 200, activa.get_data(as_text=True)
    assert activa.get_json() == archivada
    assert _exportar(app, datos["admin_a"], e).status_code == 404


@pytest.mark.parametrize("quien", ["superadmin", "marca", "admin_a"])
def test_pueden_exportar(app, datos, quien):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"ExpOk {datos['s']}")

    assert _exportar(app, datos[quien], _id_ecoe(ids)).status_code == 200


@pytest.mark.parametrize("quien", ["admin_b", "evaluador", "coordinador"])
def test_no_pueden_exportar(app, datos, quien):
    ids = _ecoe_completa(datos["org_a"], datos["coordinador"], f"ExpNo {datos['s']}")

    assert _exportar(app, datos[quien], _id_ecoe(ids)).status_code == 403


def test_exportar_no_existe_da_404(app, datos):
    assert _exportar(app, datos["admin_a"], 99999999).status_code == 404
