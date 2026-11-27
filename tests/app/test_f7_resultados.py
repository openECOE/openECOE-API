"""F7: resultados e informes que no fallan en silencio."""
import base64
import http.server
import logging
import threading
import uuid
import zipfile
from types import SimpleNamespace

import pandas as pd
import pytest

PASSWORD = "1234567890"
API_PREFIX = "/backend/api/v1"
PIXEL = "data:image/png;base64," + base64.b64encode(
    base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg==")
).decode()


def _auth(email):
    token = base64.b64encode(f"{email}:{PASSWORD}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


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


def _superadmin():
    from app.model.User import User

    user = User.query.filter_by(email="admin@openecoe.es").first()
    user.encode_password(PASSWORD)
    return user


def _crear_ecoe(con_datos=False):
    """ECOE nueva. Con `con_datos`: un estudiante, un área, una estación y una pregunta, pero sin respuestas."""
    from app.model import db
    from app.model.Area import Area
    from app.model.ECOE import ECOE
    from app.model.Organization import Organization
    from app.model.Question import Question
    from app.model.Station import Station
    from app.model.Student import Student

    sufijo = uuid.uuid4().hex[:8]
    admin = _superadmin()
    ecoe = ECOE(name=f"ECOE f7 {sufijo}", id_organization=Organization.query.first().id, id_coordinator=admin.id)
    db.session.add(ecoe)
    db.session.flush()
    area = None
    if con_datos:
        area = Area(id_ecoe=ecoe.id, name=f"Area {sufijo}", code="1")
        station = Station(id_ecoe=ecoe.id, name=f"Est {sufijo}", order=1, id_manager=admin.id)
        db.session.add_all([area, station, Student(id_ecoe=ecoe.id, name="Ana", surnames="Pérez", dni="1")])
        db.session.flush()
        db.session.add(Question(id_area=area.id, id_station=station.id, order=1, max_points=2,
                                question_schema='{"type": "radio", "reference": "r", "description": "d"}'))
    db.session.commit()
    return ecoe, area


@pytest.mark.usefixtures("client_class")
class TestRutasDeResultados:
    def _get(self, ecoe, ruta, **kw):
        return self.client.get(f"{API_PREFIX}/ecoes/{ecoe.id}/{ruta}", headers=_auth("admin@openecoe.es"), **kw)

    def test_ecoe_vacia_devuelve_200(self):
        ecoe, _ = _crear_ecoe()
        assert self._get(ecoe, "results").json == []
        assert self._get(ecoe, "results/item-score").json == []
        assert self._get(ecoe, "results/variables").status_code == 200
        r = self._get(ecoe, "results-csv")
        assert r.status_code == 200
        cabecera = r.data.decode("utf-8-sig").splitlines()[0]
        assert '"id_student"' in cabecera and '"perc_total"' in cabecera

    def test_ecoe_sin_respuestas_devuelve_ceros(self):
        ecoe, area = _crear_ecoe(con_datos=True)
        r = self._get(ecoe, "results")
        assert r.status_code == 200 and len(r.json) == 1
        assert r.json[0]["points"] == 0 and r.json[0]["max_points"] == 2
        r = self._get(ecoe, "results-csv")
        assert r.status_code == 200
        lineas = r.data.decode("utf-8-sig").splitlines()
        assert len(lineas) == 2 and "Ana" in lineas[1]
        assert self._get(ecoe, "results/item-score").status_code == 200
        r = self._get(ecoe, f"results-area?area={area.id}")
        assert r.status_code == 200 and r.json[0]["punt"] == 0

    def test_ecoe_con_preguntas_y_sin_estudiantes(self):
        ecoe, area = _crear_ecoe(con_datos=True)
        from app.model import db
        from app.model.Student import Student

        Student.query.filter_by(id_ecoe=ecoe.id).delete()
        db.session.commit()
        assert self._get(ecoe, "results").json == []
        assert self._get(ecoe, "results-csv").status_code == 200
        assert self._get(ecoe, f"results-area?area={area.id}").json == []

    def test_area_sin_preguntas_devuelve_lista_vacia(self):
        from app.model import db
        from app.model.Area import Area

        ecoe, _ = _crear_ecoe(con_datos=True)
        vacia = Area(id_ecoe=ecoe.id, name="Vacía", code="9")
        db.session.add(vacia)
        db.session.commit()
        r = self._get(ecoe, f"results-area?area={vacia.id}")
        assert r.status_code == 200 and r.json == []

    @pytest.mark.parametrize("query", ["", "?area=abc", "?area=1;DROP TABLE area", "?area=", "?area=%C2%B2",
                                       "?area=99999999999999999999", "?area=1234567890"])
    def test_area_invalida_da_400_con_json(self, query):
        ecoe, _ = _crear_ecoe()
        r = self._get(ecoe, "results-area" + query)
        assert r.status_code == 400
        assert r.json["status"] == 400 and r.json["message"]

    def test_area_de_otra_ecoe_da_404_con_json(self):
        ecoe, _ = _crear_ecoe()
        _, area_ajena = _crear_ecoe(con_datos=True)
        r = self._get(ecoe, f"results-area?area={area_ajena.id}")
        assert r.status_code == 404
        assert r.json["status"] == 404 and r.json["message"]

    def test_error_inesperado_sale_como_json_y_se_registra(self, monkeypatch, caplog):
        ecoe, _ = _crear_ecoe()

        def falla(*args, **kwargs):
            raise RuntimeError("fallo interno")

        monkeypatch.setattr("app.api.ecoe.resultados_evaluativo_ecoe", falla)
        with caplog.at_level(logging.ERROR):
            r = self._get(ecoe, "results")
        assert r.status_code == 500
        assert r.json["status"] == 500 and "resultados" in r.json["message"]
        assert not r.data.startswith(b"ko")
        assert any(rec.exc_info and "fallo interno" in str(rec.exc_info[1]) for rec in caplog.records)

    def test_csv_con_error_no_usa_el_error_como_fichero(self, monkeypatch):
        ecoe, _ = _crear_ecoe()
        monkeypatch.setattr("app.api.ecoe.resultados_evaluativo_ecoe", lambda **kw: (_ for _ in ()).throw(ValueError("x")))
        r = self._get(ecoe, "results-csv")
        assert r.status_code == 500 and r.json["status"] == 500


def _usuario_admin(ecoe):
    from app.model import db
    from app.model.Organization import Organization
    from app.model.User import Permission, PermissionType, Role, RoleType, User

    sufijo = uuid.uuid4().hex[:8]
    user = User(id_organization=Organization.query.first().id, email=f"adm-{sufijo}@test.es", password="x",
                name="T", surname="T")
    db.session.add(user)
    db.session.flush()
    user.encode_password(PASSWORD)
    db.session.add(Role(id_user=user.id, name=RoleType.ADMIN))
    for permiso in (PermissionType.READ, PermissionType.MANAGE):
        db.session.add(Permission(id_user=user.id, name=permiso, id_object=ecoe.id, object="ecoes"))
    db.session.commit()
    return user


@pytest.mark.usefixtures("client_class")
class TestInformes:
    def test_otro_administrador_recibe_el_trabajo_vigente(self):
        from app.model import db
        from app.model.Job import Job

        ecoe, _ = _crear_ecoe()
        sufijo = uuid.uuid4().hex[:8]
        job_r = Job(id=f"f7r-{sufijo}", name="r", description="r", user_id=_superadmin().id)
        job_c = Job(id=f"f7c-{sufijo}", name="c", description="c", user_id=_superadmin().id)
        db.session.add_all([job_r, job_c])
        db.session.flush()
        ecoe.id_job_reports, ecoe.id_job_csv = job_r.id, job_c.id
        db.session.commit()
        otro = _usuario_admin(ecoe)

        r = self.client.get(f"{API_PREFIX}/ecoes/{ecoe.id}/results/report", headers=_auth(otro.email))
        assert r.status_code == 200 and [j["$uri"] for j in r.json] == [f"{API_PREFIX}/jobs/{job_r.id}"]
        r = self.client.get(f"{API_PREFIX}/ecoes/{ecoe.id}/csv", headers=_auth(otro.email))
        assert r.status_code == 200 and [j["$uri"] for j in r.json] == [f"{API_PREFIX}/jobs/{job_c.id}"]

    def test_sin_plantilla_da_409_y_no_crea_trabajo(self, monkeypatch):
        from app.model.Job import Job

        ecoe, _ = _crear_ecoe()
        antes = Job.query.count()
        from app.model.User import User

        monkeypatch.setattr(User, "launch_job", lambda *a, **k: pytest.fail("no debe lanzar el trabajo"))
        r = self.client.post(f"{API_PREFIX}/ecoes/{ecoe.id}/results/report", headers=_auth("admin@openecoe.es"))
        assert r.status_code == 409
        assert r.json == {"message": "La ECOE no tiene plantilla de informe", "status": 409}
        assert Job.query.count() == antes


@pytest.fixture
def trabajo_actual(monkeypatch):
    """Simula el trabajo de RQ en curso para que `finish_job` pueda marcarlo."""
    from app.model import db
    from app.model.Job import Job

    job = Job(id=f"f7-{uuid.uuid4().hex[:12]}", name="n", description="d", user_id=_superadmin().id)
    db.session.add(job)
    db.session.commit()
    monkeypatch.setattr("app.jobs.get_current_job",
                        lambda: SimpleNamespace(id=job.id, meta={}, save_meta=lambda: None))
    return job


def _datos_informe(monkeypatch):
    estudiantes = pd.DataFrame([{"student_id": 1, "name": "Ana", "surnames": "P", "full_name": "Ana P",
                                 "ref_ecoe": "M R 1"}])
    monkeypatch.setattr("app.statistics.export_ecoe.get_ecoe_data", lambda id_ecoe: pd.DataFrame())
    monkeypatch.setattr("app.statistics.calculations.get_report_data", lambda df: estudiantes)


def _plantilla(ecoe, html):
    from app.model import db
    from app.model.ReportTemplate import ReportTemplate

    db.session.add(ReportTemplate(id_ecoe=ecoe.id, html=html))
    db.session.commit()


def _refrescar(job):
    from app.model import db
    from app.model.Job import Job

    db.session.expire_all()
    return db.session.get(Job, job.id)


class TestGenerarInformes:
    def test_sin_plantilla_termina_el_trabajo_con_error(self, trabajo_actual, monkeypatch):
        from app.jobs.statistics import generate_reports

        _datos_informe(monkeypatch)
        ecoe, _ = _crear_ecoe()
        generate_reports(ecoe.id)
        job = _refrescar(trabajo_actual)
        assert job.complete is True and job.finished is not None and job.file is None

    def test_plantilla_jinja_maliciosa_termina_con_error(self, trabajo_actual, monkeypatch, caplog):
        from app.jobs.statistics import generate_reports

        _datos_informe(monkeypatch)
        ecoe, _ = _crear_ecoe()
        _plantilla(ecoe, "<p>{{ ''.__class__.__mro__ }}</p>")
        with caplog.at_level(logging.ERROR):
            generate_reports(ecoe.id)
        job = _refrescar(trabajo_actual)
        assert job.complete is True and job.file is None
        assert any("SecurityError" in str(rec.exc_info[0]) for rec in caplog.records if rec.exc_info)

    def test_entorno_jinja_es_sandbox_con_autoescape(self):
        from jinja2.sandbox import SandboxedEnvironment, SecurityError

        from app.jobs.report_security import template_environment

        env = template_environment()
        assert isinstance(env, SandboxedEnvironment)
        assert env.from_string("{{ x }}").render(x="<b>") == "&lt;b&gt;"
        with pytest.raises(SecurityError):
            env.from_string("{{ ''.__class__.__mro__ }}").render()

    def test_pdf_bloquea_http_y_file_y_conserva_data(self, trabajo_actual, monkeypatch, caplog):
        from app.jobs.statistics import generate_reports

        peticiones = []

        class Sumidero(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                peticiones.append(self.path)
                self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        servidor = http.server.HTTPServer(("127.0.0.1", 0), Sumidero)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        try:
            _datos_informe(monkeypatch)
            ecoe, _ = _crear_ecoe()
            _plantilla(ecoe, f'<link rel="stylesheet" href="file:///etc/passwd">'
                             f'<img src="http://127.0.0.1:{servidor.server_port}/interno">'
                             f'<img src="{PIXEL}"><p>{{{{ full_name }}}}</p>')
            with caplog.at_level(logging.WARNING):
                generate_reports(ecoe.id)
        finally:
            servidor.shutdown()

        assert peticiones == []
        job = _refrescar(trabajo_actual)
        assert job.complete is True and job.file == f"grades-ecoe{ecoe.id}.zip"
        avisos = [rec.getMessage() for rec in caplog.records if rec.name == "app.jobs.report_security"]
        assert any("file:///etc/passwd" in a for a in avisos) and any("/interno" in a for a in avisos)

        import os

        from flask import current_app

        ruta = os.path.join(os.path.dirname(current_app.instance_path), current_app.config.get("DEFAULT_ARCHIVE_ROUTE"),
                            job.file)
        with zipfile.ZipFile(ruta) as zf:
            pdf = zf.read(zf.namelist()[0])
        os.remove(ruta)
        assert pdf.startswith(b"%PDF") and b"/Subtype /Image" in pdf


class TestUrlFetcher:
    def test_solo_permite_data_y_hosts_https_configurados(self):
        from app.jobs.report_security import is_url_allowed

        hosts = frozenset({"logos.umh.es"})
        assert is_url_allowed(PIXEL, hosts)
        assert is_url_allowed("https://logos.umh.es/logo.png", hosts)
        assert is_url_allowed("https://LOGOS.umh.es:443/logo.png", hosts)
        for url in ("http://logos.umh.es/logo.png", "https://otro.es/logo.png", "file:///etc/passwd",
                    "ftp://logos.umh.es/x", "https://logos.umh.es.evil.es/x", "https://logos.umh.es@evil.es/x",
                    "https://user@logos.umh.es/x", "https://logos.umh.es:8443/x", "//logos.umh.es/x", "logo.png"):
            assert not is_url_allowed(url, hosts), url

    def test_por_defecto_solo_data(self, monkeypatch):
        from app.jobs.report_security import report_url_fetcher

        monkeypatch.delenv("OPENECOE_REPORT_ALLOWED_HOSTS", raising=False)
        fetcher = report_url_fetcher()
        for url in ("https://logos.umh.es/logo.png", "http://127.0.0.1:1/x", "file:///etc/passwd"):
            with pytest.raises(ValueError):
                fetcher.fetch(url)
        assert fetcher.fetch(PIXEL).url.startswith("data:")

    def test_hosts_desde_la_variable_de_entorno(self, monkeypatch):
        from app.jobs.report_security import allowed_hosts

        monkeypatch.setenv("OPENECOE_REPORT_ALLOWED_HOSTS", " Logos.umh.es , cdn.umh.es,")
        assert allowed_hosts() == {"logos.umh.es", "cdn.umh.es"}
        monkeypatch.delenv("OPENECOE_REPORT_ALLOWED_HOSTS")
        assert allowed_hosts() == frozenset()

    def test_host_permitido_llega_al_fetcher_de_weasyprint(self, monkeypatch):
        from weasyprint.urls import URLFetcher

        from app.jobs.report_security import report_url_fetcher

        llamadas = []
        monkeypatch.setattr(URLFetcher, "fetch", lambda self, url, headers=None: llamadas.append(url) or "respuesta")
        fetcher = report_url_fetcher(hosts=["logos.umh.es"])
        assert fetcher.fetch("https://logos.umh.es/logo.png") == "respuesta"
        assert llamadas == ["https://logos.umh.es/logo.png"]
        with pytest.raises(ValueError):
            fetcher.fetch("https://otro.es/logo.png")
        assert len(llamadas) == 1


class TestRonda2:
    def test_estado_sin_organizacion_da_503_json(self, monkeypatch):
        from app.status import bp  # noqa: F401
        from flask import current_app

        class Vacia:
            @staticmethod
            def first():
                return None

        monkeypatch.setattr("app.status.Organization", type("O", (), {"query": Vacia}))
        r = current_app.test_client().get("/backend/status/")
        assert r.status_code == 503 and r.json["status"] == 503

    def test_zip_parcial_se_borra_si_make_archive_falla(self, trabajo_actual, monkeypatch):
        import os
        import shutil

        from flask import current_app

        from app.jobs.statistics import generate_reports

        _datos_informe(monkeypatch)
        ecoe, _ = _crear_ecoe()
        _plantilla(ecoe, "<p>{{ full_name }}</p>")
        archivo = os.path.join(os.path.dirname(current_app.instance_path), current_app.config.get("DEFAULT_ARCHIVE_ROUTE"))
        parcial = os.path.join(archivo, f"grades-ecoe{ecoe.id}.zip")

        def falla(base, *a, **k):
            open(base + ".zip", "wb").write(b"parcial")
            raise OSError("disco lleno")

        monkeypatch.setattr(shutil, "make_archive", falla)
        generate_reports(ecoe.id)
        assert not os.path.exists(parcial) and not os.path.exists(os.path.join(archivo, f"ecoe-{ecoe.id}"))
        assert _refrescar(trabajo_actual).file is None

    def test_export_csv_parametrizado(self, trabajo_actual, caplog):
        from sqlalchemy.exc import SQLAlchemyError

        from app.jobs.statistics import export_csv
        from app.model.Organization import Organization

        ecoe, _ = _crear_ecoe(con_datos=True)
        org = str(Organization.query.first().id)
        # Sin respuestas el export puede terminar con error, pero nunca por la consulta parametrizada.
        with caplog.at_level(logging.ERROR):
            export_csv(identidad="1", ecoe=str(ecoe.id), organization=org)
        assert not any(isinstance(rec.exc_info[1], SQLAlchemyError) for rec in caplog.records if rec.exc_info)
        assert _refrescar(trabajo_actual).complete is True
        # Una cadena no numérica ya no llega al SQL: falla antes con ValueError y el trabajo termina marcado.
        caplog.clear()
        with caplog.at_level(logging.ERROR):
            export_csv(identidad="1", ecoe="1 OR 1=1")
        assert any(isinstance(rec.exc_info[1], ValueError) for rec in caplog.records if rec.exc_info)
