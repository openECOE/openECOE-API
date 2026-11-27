import base64
import io
import os
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest

PASSWORD = "1234567890"
API_PREFIX = "/backend/api/v1"
COLUMNS = ["shift_code", "time_start", "round_code", "name", "surnames", "dni", "id_planner", "planner_order"]


def _auth(email):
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


def _xlsx(rows, columns=COLUMNS, nombre="planificadores.xlsx"):
    df = pd.DataFrame(rows, columns=columns)
    buffer = io.BytesIO()
    df.to_excel(buffer, index=False, engine="openpyxl")
    buffer.seek(0)
    return {"file": (buffer, nombre)}


def _fila(dni="11111111A", turno="T1", ronda="R1", id_planner=1, orden=1):
    return [turno, "2026-01-01 09:00", ronda, "Ana", "Pérez", dni, id_planner, orden]


@pytest.fixture
def datos():
    """Dos ECOE con el mismo DNI y los mismos códigos de turno y ronda."""
    from datetime import datetime

    from app.model import db
    from app.model.ECOE import ECOE
    from app.model.Organization import Organization
    from app.model.Round import Round
    from app.model.Shift import Shift
    from app.model.Student import Student
    from app.model.User import User

    sufijo = uuid.uuid4().hex[:8]
    org = Organization.query.first()
    admin = User.query.filter_by(email="admin@openecoe.es").first()
    admin.encode_password(PASSWORD)
    resultado = {"org": org}
    for clave in ("e1", "e2"):
        ecoe = ECOE(name=f"ECOE {clave} {sufijo}", id_organization=org.id, id_coordinator=admin.id)
        db.session.add(ecoe)
        db.session.flush()
        turnos = [Shift(id_ecoe=ecoe.id, shift_code=c, time_start=datetime(2026, 1, 1, 9)) for c in ("T1", "T2")]
        rondas = [Round(id_ecoe=ecoe.id, round_code=c, description=c) for c in ("R1", "R2")]
        estudiantes = [
            Student(id_ecoe=ecoe.id, name="Ana", surnames="Pérez", dni="11111111A"),
            Student(id_ecoe=ecoe.id, name="Luis", surnames="Gil", dni="22222222B"),
        ]
        db.session.add_all(turnos + rondas + estudiantes)
        db.session.flush()
        resultado[clave] = ecoe
        resultado[clave + "_estudiantes"] = estudiantes
    db.session.commit()
    return resultado


def _estado(ecoe_id):
    from app.model.Student import Student

    return {s.dni: (s.id_planner, s.planner_order) for s in Student.query.filter_by(id_ecoe=ecoe_id)}


@pytest.mark.usefixtures("client_class")
class TestImportarPlanificadores:
    def _importar(self, ecoe, **kwargs):
        return self.client.post(
            f"{API_PREFIX}/ecoes/{ecoe.id}/planners/import",
            data=kwargs.get("data"),
            content_type="multipart/form-data",
            headers=_auth("admin@openecoe.es"),
        )

    def test_importacion_correcta(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([_fila(), _fila("22222222B", orden=2)]))
        assert r.status_code == 200
        assert r.json == {"imported": 2}
        estado = _estado(datos["e2"].id)
        assert estado["11111111A"][1] == 1 and estado["22222222B"][1] == 2
        assert estado["11111111A"][0] == estado["22222222B"][0] is not None

    def test_solo_afecta_a_la_ecoe_de_la_url(self, datos):
        assert self._importar(datos["e1"], data=_xlsx([_fila(id_planner=5)])).status_code == 200
        antes = _estado(datos["e1"].id)
        r = self._importar(datos["e2"], data=_xlsx([_fila(id_planner=5, orden=7)]))
        assert r.status_code == 200
        assert _estado(datos["e1"].id) == antes
        pid2, orden2 = _estado(datos["e2"].id)["11111111A"]
        assert orden2 == 7 and pid2 != antes["11111111A"][0]

        from app.model import db
        from app.model.Planner import Planner

        planner = db.session.get(Planner, pid2)
        assert planner.shift.id_ecoe == datos["e2"].id and planner.round.id_ecoe == datos["e2"].id

    def test_reimportar_el_mismo_fichero_es_idempotente(self, datos):
        fichero = _xlsx([_fila(), _fila("22222222B", orden=2)])["file"][0].getvalue()

        def subir():
            return self._importar(datos["e2"], data={"file": (io.BytesIO(fichero), "p.xlsx")})

        r1 = subir()
        estado = _estado(datos["e2"].id)
        r2 = subir()
        assert r1.json == r2.json == {"imported": 2}
        assert _estado(datos["e2"].id) == estado

    def test_dni_inexistente_es_400_y_no_cambia_nada(self, datos):
        antes = _estado(datos["e2"].id)
        r = self._importar(datos["e2"], data=_xlsx([_fila(), _fila("99999999Z", orden=2)]))
        assert r.status_code == 400
        assert [e["row"] for e in r.json["errors"]] == [3]
        assert "99999999Z" in r.json["errors"][0]["message"]
        assert r.json["message"]
        assert _estado(datos["e2"].id) == antes

    def test_dni_de_otra_ecoe_no_vale(self, datos):
        from app.model import db
        from app.model.Student import Student

        db.session.add(Student(id_ecoe=datos["e1"].id, name="X", surnames="Y", dni="33333333C"))
        db.session.commit()
        r = self._importar(datos["e2"], data=_xlsx([_fila("33333333C")]))
        assert r.status_code == 400 and r.json["errors"][0]["row"] == 2

    def test_columnas_obligatorias_ausentes(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([["T1", "11111111A"]], columns=["shift_code", "dni"]))
        assert r.status_code == 400
        for columna in ("round_code", "id_planner", "planner_order"):
            assert columna in r.json["message"]
        assert "shift_code" not in r.json["message"] and "dni" not in r.json["message"]

    def test_columnas_opcionales_pueden_faltar(self, datos):
        columnas = ["dni", "shift_code", "round_code", "id_planner", "planner_order"]
        r = self._importar(datos["e2"], data=_xlsx([["11111111A", "T1", "R1", 1, 1]], columns=columnas))
        assert r.status_code == 200 and r.json == {"imported": 1}

    def test_cero_es_un_valor(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([_fila(id_planner=0, orden=0)]))
        assert r.status_code == 200
        assert _estado(datos["e2"].id)["11111111A"][1] == 0

    @pytest.mark.parametrize("planner,orden", [("abc", 1), (1, "x"), (-1, 1), (1, -3), (1.5, 1), (None, 1), (1, None)])
    def test_numeros_invalidos(self, datos, planner, orden):
        r = self._importar(datos["e2"], data=_xlsx([_fila(id_planner=planner, orden=orden)]))
        assert r.status_code == 400 and r.json["errors"][0]["row"] == 2

    def test_turno_o_ronda_inexistentes(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([_fila(turno="NO"), _fila("22222222B", ronda="NO", orden=2)]))
        assert r.status_code == 400
        assert [e["row"] for e in r.json["errors"]] == [2, 3]

    def test_duplicados_dentro_del_fichero(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([_fila(), _fila("22222222B", id_planner=1, orden=1)]))
        assert r.status_code == 400
        assert [e["row"] for e in r.json["errors"]] == [3]

    def test_maximo_100_errores(self, datos):
        filas = [_fila(f"X{i}") for i in range(150)]
        r = self._importar(datos["e2"], data=_xlsx(filas))
        assert r.status_code == 400
        assert len(r.json["errors"]) == 100 and r.json["errors"][-1]["row"] == 101

    def test_excel_ilegible_mensaje_generico(self, datos):
        r = self._importar(datos["e2"], data={"file": (io.BytesIO(b"no soy un excel"), "p.xlsx")})
        assert r.status_code == 400
        assert "/" not in r.json["message"] and "Traceback" not in r.json["message"]
        assert "openpyxl" not in r.json["message"].lower()

    def test_extension_no_valida(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([_fila()], nombre="p.csv"))
        assert r.status_code == 400 and ".xlsx" in r.json["message"]

    def test_sin_fichero(self, datos):
        assert self._importar(datos["e2"], data={}).status_code == 400

    def test_tamano_maximo(self, app, datos, monkeypatch):
        monkeypatch.setitem(app.config, "IMPORT_MAX_BYTES", 100)
        r = self._importar(datos["e2"], data=_xlsx([_fila()]))
        assert r.status_code == 400 and "tamaño" in r.json["message"]
        assert _estado(datos["e2"].id)["11111111A"] == (None, None)

    def test_mismo_turno_ronda_orden_con_distinto_id_planner(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([_fila(id_planner=1, orden=3), _fila("22222222B", id_planner=2, orden=3)]))
        assert r.status_code == 400
        assert r.json["errors"] == [{"row": 3, "message": r.json["errors"][0]["message"]}]
        assert "fila 2" in r.json["errors"][0]["message"]

    def test_plaza_ocupada_por_estudiante_fuera_del_fichero(self, datos):
        assert self._importar(datos["e2"], data=_xlsx([_fila(orden=1)])).status_code == 200
        r = self._importar(datos["e2"], data=_xlsx([_fila("22222222B", orden=1)]))
        assert r.status_code == 400 and r.json["errors"][0]["row"] == 2
        assert "ocupado" in r.json["errors"][0]["message"]
        # Si el ocupante también está en el fichero (lo mueve), es válido.
        r = self._importar(datos["e2"], data=_xlsx([_fila("22222222B", orden=1), _fila(orden=2)]))
        assert r.status_code == 200 and r.json == {"imported": 2}

    def test_id_planner_enorme_no_se_usa_como_clave(self, datos):
        from app.model import db
        from app.model.Planner import Planner

        r = self._importar(datos["e2"], data=_xlsx([_fila(id_planner=2000000000)]))
        assert r.status_code == 200
        pid = _estado(datos["e2"].id)["11111111A"][0]
        assert pid < 1000000
        assert db.session.get(Planner, pid) is not None

    @pytest.mark.parametrize("orden", [100001, 10 ** 12])
    def test_planner_order_fuera_de_rango(self, datos, orden):
        r = self._importar(datos["e2"], data=_xlsx([_fila(orden=orden)]))
        assert r.status_code == 400 and r.json["errors"][0]["row"] == 2

    def test_zip_bomb(self, app, datos, monkeypatch):
        monkeypatch.setitem(app.config, "IMPORT_MAX_UNCOMPRESSED_BYTES", 10000)
        bomba = io.BytesIO()
        with zipfile.ZipFile(bomba, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("relleno.xml", b"0" * 5_000_000)
        assert len(bomba.getvalue()) < 100000
        r = self._importar(datos["e2"], data={"file": (io.BytesIO(bomba.getvalue()), "p.xlsx")})
        assert r.status_code == 400 and "demasiado grande" in r.json["message"]

    def test_no_es_zip(self, datos):
        r = self._importar(datos["e2"], data={"file": (io.BytesIO(b"x" * 50), "p.xlsx")})
        assert r.status_code == 400 and "no es un .xlsx" in r.json["message"]

    def test_demasiadas_filas(self, app, datos, monkeypatch):
        monkeypatch.setitem(app.config, "IMPORT_MAX_ROWS", 3)
        r = self._importar(datos["e2"], data=_xlsx([_fila("11111111A", orden=i) for i in range(1, 5)]))
        assert r.status_code == 400 and "filas" in r.json["message"]

    def test_content_length_excesivo_se_rechaza_antes_de_leer(self, app, datos, monkeypatch):
        monkeypatch.setitem(app.config, "IMPORT_MAX_BYTES", 100)
        r = self.client.post(
            f"{API_PREFIX}/ecoes/{datos['e2'].id}/planners/import",
            data=b"x" * (2 * 1024 * 1024), content_type="multipart/form-data; boundary=x",
            headers=_auth("admin@openecoe.es"),
        )
        assert r.status_code == 400 and "tamaño" in r.json["message"]

    def test_valores_largos_se_recortan_en_los_mensajes(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([_fila("Z" * 500)]))
        assert r.status_code == 400
        assert len(r.json["errors"][0]["message"]) < 200

    def test_solo_cabecera_importa_cero(self, datos):
        r = self._importar(datos["e2"], data=_xlsx([]))
        assert r.status_code == 200 and r.json == {"imported": 0}

    def test_sin_manage_es_403_y_no_toca_nada(self, datos):
        from app.model import db
        from app.model.User import Permission, PermissionType, User

        user = User(id_organization=datos["org"].id, email="lector-f8@test.es", password="x", name="L", surname="L")
        db.session.add(user)
        db.session.flush()
        user.encode_password(PASSWORD)
        db.session.add(Permission(id_user=user.id, name=PermissionType.READ, id_object=datos["e2"].id, object="ecoes"))
        db.session.commit()
        r = self.client.post(
            f"{API_PREFIX}/ecoes/{datos['e2'].id}/planners/import",
            data=_xlsx([_fila()]), content_type="multipart/form-data", headers=_auth(user.email),
        )
        assert r.status_code == 403
        assert _estado(datos["e2"].id)["11111111A"] == (None, None)


@pytest.mark.usefixtures("client_class")
class TestExportarPlanificadores:
    def _asignar(self, datos):
        r = self.client.post(
            f"{API_PREFIX}/ecoes/{datos['e2'].id}/planners/import",
            data=_xlsx([_fila(), _fila("22222222B", orden=2)]),
            content_type="multipart/form-data", headers=_auth("admin@openecoe.es"),
        )
        assert r.status_code == 200

    def _exportar(self, ecoe_id):
        return self.client.get(f"{API_PREFIX}/ecoes/{ecoe_id}/planners/export", headers=_auth("admin@openecoe.es"))

    def test_exporta_en_memoria_solo_la_ecoe(self, app, datos):
        self._asignar(datos)
        archivo = os.path.join(os.path.dirname(app.instance_path), app.config["DEFAULT_ARCHIVE_ROUTE"])
        antes = set(os.listdir(archivo)) if os.path.isdir(archivo) else None
        r = self._exportar(datos["e2"].id)
        assert r.status_code == 200
        df = pd.read_excel(io.BytesIO(r.data), engine="openpyxl", dtype=str)
        assert sorted(df["dni"]) == ["11111111A", "22222222B"]
        assert (set(os.listdir(archivo)) if os.path.isdir(archivo) else None) == antes
        # La otra ECOE exporta solo sus estudiantes (sin plaza, con id_planner vacío).
        df1 = pd.read_excel(io.BytesIO(self._exportar(datos["e1"].id).data), engine="openpyxl", dtype=str)
        assert sorted(df1["dni"]) == ["11111111A", "22222222B"] and df1["id_planner"].isna().all()

    def _roundtrip_datos(self, datos):
        from datetime import datetime

        from app.model import db
        from app.model.Round import Round
        from app.model.Shift import Shift
        from app.model.Student import Student

        e = datos["e2"]
        db.session.add_all([
            Shift(id_ecoe=e.id, shift_code="-1", time_start=datetime(2026, 1, 1, 9)),
            Student(id_ecoe=e.id, name="Eva", surnames="Sin plaza", dni="44444444D"),
            Student(id_ecoe=e.id, name="Raro", surnames="Dni", dni="=1+1"),
        ])
        db.session.commit()
        r = self.client.post(
            f"{API_PREFIX}/ecoes/{e.id}/planners/import",
            data=_xlsx([_fila(turno="-1", orden=1), _fila("'=1+1", turno="T2", ronda="R2", orden=2)]),
            content_type="multipart/form-data", headers=_auth("admin@openecoe.es"),
        )
        assert r.status_code == 200

    def test_roundtrip_exportar_importar(self, datos):
        self._roundtrip_datos(datos)
        antes = _estado(datos["e2"].id)
        assert antes["44444444D"] == (None, None) and antes["=1+1"][1] == 2
        exportado = self._exportar(datos["e2"].id).data
        r = self.client.post(
            f"{API_PREFIX}/ecoes/{datos['e2'].id}/planners/import",
            data={"file": (io.BytesIO(exportado), "e.xlsx")},
            content_type="multipart/form-data", headers=_auth("admin@openecoe.es"),
        )
        assert r.status_code == 200, r.json
        assert r.json == {"imported": 2}  # el estudiante sin plaza se ignora
        assert _estado(datos["e2"].id) == antes

    def test_fila_a_medias_vacia_es_error(self, datos):
        fila = _fila()
        fila[2] = None  # ronda vacía, resto con valor
        r = self.client.post(
            f"{API_PREFIX}/ecoes/{datos['e2'].id}/planners/import",
            data=_xlsx([fila]), content_type="multipart/form-data", headers=_auth("admin@openecoe.es"),
        )
        assert r.status_code == 400 and r.json["errors"][0]["row"] == 2

    def test_fila_vacia_no_modifica_al_estudiante(self, datos):
        self._asignar(datos)
        antes = _estado(datos["e2"].id)
        vacia = ["", None, "", "Ana", "Pérez", "11111111A", None, None]
        r = self.client.post(
            f"{API_PREFIX}/ecoes/{datos['e2'].id}/planners/import",
            data=_xlsx([vacia]), content_type="multipart/form-data", headers=_auth("admin@openecoe.es"),
        )
        assert r.status_code == 200 and r.json == {"imported": 0}
        assert _estado(datos["e2"].id) == antes

    def test_comilla_inicial_solo_se_quita_antes_de_formula(self):
        from app.statistics.import_planners import _unquote

        assert _unquote("'=A") == "=A" and _unquote("'-1") == "-1" and _unquote("'@x") == "@x" and _unquote("'+1") == "+1"
        assert _unquote("'A") == "'A" and _unquote("''=A") == "''=A" and _unquote("'") == "'" and _unquote("A'=") == "A'="

    def test_exportacion_neutraliza_formulas(self, datos):
        from app.model import db

        datos["e2_estudiantes"][0].name = "=CMD()"
        datos["e2_estudiantes"][0].surnames = "@x"
        datos["e2_estudiantes"][1].name = "-1+1"
        db.session.commit()
        self._asignar(datos)
        df = pd.read_excel(io.BytesIO(self._exportar(datos["e2"].id).data), engine="openpyxl", dtype=str)
        assert set(df["name"]) == {"'=CMD()", "'-1+1"}
        assert "'@x" in set(df["surnames"])
        assert sorted(df["dni"]) == ["11111111A", "22222222B"]

    def test_exportacion_neutraliza_dni(self, datos):
        from app.model import db

        datos["e2_estudiantes"][0].dni = "=2+2"
        db.session.commit()
        df = pd.read_excel(io.BytesIO(self._exportar(datos["e2"].id).data), engine="openpyxl", dtype=str)
        assert "'=2+2" in set(df["dni"])

    def test_seis_exportaciones_simultaneas(self, app, datos):
        self._asignar(datos)
        ecoe_id = datos["e2"].id

        def exportar(_):
            with app.test_client() as cliente:
                r = cliente.get(f"{API_PREFIX}/ecoes/{ecoe_id}/planners/export", headers=_auth("admin@openecoe.es"))
                return r.status_code, sorted(pd.read_excel(io.BytesIO(r.data), engine="openpyxl", dtype=str)["dni"])

        with ThreadPoolExecutor(max_workers=6) as pool:
            resultados = list(pool.map(exportar, range(6)))
        assert resultados == [(200, ["11111111A", "22222222B"])] * 6
