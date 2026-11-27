#  Copyright (c) 2019 Miguel Hernandez University of Elche
#  This file is part of openECOE-API.
#
#      openECOE-API is free software: you can redistribute it and/or modify
#      it under the terms of the GNU General Public License as published by
#      the Free Software Foundation, either version 3 of the License, or
#      (at your option) any later version.
#
#      openECOE-API is distributed in the hope that it will be useful,
#      but WITHOUT ANY WARRANTY; without even the implied warranty of
#      MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#      GNU General Public License for more details.
#
#      You should have received a copy of the GNU General Public License
#      along with openECOE-API.  If not, see <https://www.gnu.org/licenses/>.
from enum import Enum

from flask_login import current_user
from flask_potion import fields, signals
from flask_potion.exceptions import BackendConflict, ItemNotFound, PotionException
from flask_potion.instances import Instances
from flask_potion.routes import ItemRoute, Relation, Route
from werkzeug.exceptions import Forbidden, NotFound, Conflict, InternalServerError, BadRequest, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.api import export
from app.api._mainresource import MainManager, OpenECOEResource
from app.api.jobs import JobResource
from app.api.user import RoleType
from app.jobs import ecoe as jobs_ecoe
from app.jobs import statistics as jobs_statistics
from app.model.Area import Area
from app.model.ECOE import ECOE, NOMBRE_ECOE_VACIO, ChronoNotFound, ECOEstatus
from app.model.Job import Job
from app.model.ReportTemplate import ReportTemplate
from app.model.User import PermissionType
import os
from flask import send_file, current_app, request
from app.statistics import  resultados_evaluativo_ecoe, get_results_for_area, get_items_score, get_questions_data, get_students_planners
from app.statistics.variables import get_variables
from app.statistics.import_planners import get_student_rows_number, get_shift_rows_number, get_round_rows_number, get_assigned_planners_rows_number, set_student_in_planner, add_planner, bulk_import_planners
import io
import logging
import re
import tempfile
from contextlib import contextmanager


logger = logging.getLogger(__name__)


@contextmanager
def _statistics_errors(what):
    """Los errores inesperados de estadística salen como HTTP 500 con JSON {message, status} y se registran con traza."""
    try:
        yield
    except (HTTPException, PotionException):
        raise
    except Exception:
        logger.exception("Error al calcular %s", what)
        raise InternalServerError(description="Error al calcular %s" % what)

class Location(int, Enum):
    ARCHIVE_ONLY = 1
    INSTANCES_ONLY = 2
    BOTH = 3


class ArchiveManager(MainManager):
    def _query(self, source=Location.INSTANCES_ONLY, **kwargs):
        query = super()._query(**kwargs)

        if query is None:
            return query
        elif source == Location.BOTH:
            return query
        elif source == Location.ARCHIVE_ONLY:
            return query.filter(getattr(self.model, "status") == ECOEstatus.ARCHIVED)
        else:
            return query.filter(getattr(self.model, "status") != ECOEstatus.ARCHIVED)

    def instances(self, where=None, sort=None, source=Location.INSTANCES_ONLY):
        query = self._query(source)
        if where:
            expressions = [
                self._expression_for_condition(condition) for condition in where
            ]
            query = self._query_filter(query, self._and_expression(expressions))
        if sort:
            query = self._query_order_by(query, sort)
        return query

    def archive_instances(self, page, per_page, where=None, sort=None):
        return self.instances(
            where=where, sort=sort, source=Location.ARCHIVE_ONLY
        ).paginate(page=page, per_page=per_page)

    def read(self, id, source=Location.INSTANCES_ONLY):
        query = self._query(source)
        if query is None:
            raise ItemNotFound(self.resource, id=id)
        return self._query_filter_by_id(query, id)


# Permissions to ECOE childs resources
class EcoeChildResource(OpenECOEResource):
    class Meta:
        #Tupla permiso:cadena_que_otorga_permiso
        permissions = {
            "read": ["read:ecoe", "evaluate"],
            "create": "manage",
            "update": "manage",
            "delete": "manage",
            "manage": [
                PermissionType.MANAGE + ":ecoe",
                PermissionType.MANAGE,
                RoleType.ADMIN,
            ],
            "evaluate": [
                PermissionType.EVALUATE + ":ecoe",
                PermissionType.EVALUATE,
                "manage",
            ],
        }


class ManageOnlyToOne(fields.ToOne):
    """Referencia a otro recurso que solo se serializa con permiso ``manage`` o
    ``update`` sobre la ECOE; para el resto de usuarios sale como ``null``.

    ``self.resource`` es el recurso propietario del campo (``ecoes``); el
    referenciado (``jobs``) es ``self.target``."""

    def output(self, key, obj):
        permissions = self.resource.manager.get_permissions_for_item(obj)
        if permissions.get("manage") is not True and permissions.get("update") is not True:
            return None
        return super().output(key, obj)


class EcoeResource(OpenECOEResource):
    areas = Relation("areas")
    stations = Relation("stations")
    schedules = Relation("schedules")
    students = Relation("students")
    rounds = Relation("rounds")
    shifts = Relation("shifts")
    stages = Relation("stages")
    templates = Relation("templates")

    class Meta:
        manager = ArchiveManager
        name = "ecoes"
        model = ECOE
        natural_key = "name"
        write_only_fields = ["user"]

        permissions = {
            "read": ["manage", "read", "evaluate"],
            "create": "update",
            "update": [RoleType.ADMIN, "manage"],
            "delete": "manage",
            "manage": [PermissionType.MANAGE, RoleType.SUPERADMIN, "user:user"],
            "evaluate": [PermissionType.EVALUATE, "manage"],
        }

        exclude_routes = ["destroy"]  # we're using rel="archive" instead.

    class Schema:
        organization = fields.ToOne("organizations", nullable=True)
        user = fields.ToOne("users", nullable=True)
        status = fields.String(enum=ECOEstatus, io="r")
        job_reports = ManageOnlyToOne("jobs", nullable=True)
        job_csv = ManageOnlyToOne("jobs", nullable=True)

    @staticmethod
    def get_ecoe_dict(ecoe):
        _dict_ecoe = {
            "ecoe": [ecoe],
            "area": ecoe.areas,
            "station": ecoe.stations,
            "shift": ecoe.shifts,
            "round": ecoe.rounds,
            "student": ecoe.students,
            "schedule": ecoe.schedules,
            "stages": ecoe.stages,
        }

        _blocks = []
        for station in ecoe.stations:
            _blocks += station.blocks
            _station_questions = {
                "station_%s-question" % station.order: station.questions
            }
            _dict_ecoe = {**_dict_ecoe, **_station_questions}

        _dict_ecoe["block"] = _blocks

        for schedule in ecoe.schedules:
            _schedule_events = {"schedule_%s-event" % schedule.id: schedule.events}
            _dict_ecoe = {**_dict_ecoe, **_schedule_events}

        _student_answers = []
        for student in ecoe.students:
            _student_answers += student.answers

        _dict_ecoe["answers"] = _student_answers

        return _dict_ecoe
    
    @ItemRoute.GET(
        "/export", rel="exportItem", description="export all ECOE data to file"
    )
    def export_ecoe(self, ecoe):
        # Only can export if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden

        return export.book_dict(self.get_ecoe_dict(ecoe), filename=ecoe.name)    

    @Route.GET("/export", rel="export", description="export all ECOE data to file")
    def export_ecoes(self):
        # Only can export if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(self)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden

        _ecoes = self.manager.instances().all()

        _dict = {}

        for _ecoe in _ecoes:
            _dict_ecoe = {
                "ecoe_%s-%s" % (_ecoe.id, key): item
                for key, item in self.get_ecoe_dict(_ecoe).items()
            }
            _dict = {**_dict, **_dict_ecoe}

        return export.book_dict(_dict, filename="ECOE")

    #Recoge los datos del trabajo
    @ItemRoute.GET("/opendata", rel="getOpenDataJobs")
    def get_opendata(self, ecoe) -> fields.List(fields.Inline(JobResource)):
        # Only can get data if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden

        return current_user.jobs.filter_by(
            name="app.jobs.ecoe.export_data(id_ecoe=%s)" % ecoe.id
        )
                
    #Genera el trabajo y lo lanza en segundo plano
    @ItemRoute.POST("/opendata", rel="generateOpenData")
    def gen_opendata(self, ecoe) -> fields.Inline(JobResource):
        # Only can get data if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden
                
        _job = current_user.launch_job(
            func=jobs_ecoe.export_data,
            description="Export %s opendata" % ecoe.name,
            id_ecoe=ecoe.id,
        )

        return _job
    
    @ItemRoute.GET("/csv")
    def get_csv_asinc_ecoe(self, ecoe) -> fields.List(fields.Inline(JobResource)):
        # Only can get data if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden

        
        item = self.manager.read(ecoe.id, source=Location.INSTANCES_ONLY)
        return Job.query.filter_by(id=item.id_job_csv)

    @ItemRoute.POST("/csv")
    def gen_csv_asinc_ecoe(self, ecoe) -> fields.Inline(JobResource):
        # Only can get data if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden

        _job = current_user.launch_job(
            func=jobs_statistics.get_ecoe_data_csv,
            description="Exportar ECOE como csv: ECOE = %s" % ecoe.name,
            ecoe_id=ecoe.id,
        )
        item = self.manager.read(ecoe.id, source=Location.INSTANCES_ONLY)
        self.manager.update(item, {"id_job_csv": _job.id})
        return _job      

    @ItemRoute.GET("/results", rel='results_evaluation_ecoe')
    def send_evaluativo_ecoe(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if object_permissions.get("manage") is not True:
            raise Forbidden
        with _statistics_errors("los resultados de la ECOE"):
            return resultados_evaluativo_ecoe(ecoe=str(ecoe.id))

    @ItemRoute.GET("/results-csv", rel='results_csv')
    def send_evaluativo_ecoe_en_csv(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if object_permissions.get("manage") is not True:
            raise Forbidden

        file_path = os.path.join(os.path.dirname(current_app.instance_path), current_app.config.get("DEFAULT_ARCHIVE_ROUTE"))
        with _statistics_errors("el CSV de resultados"):
            file_name = resultados_evaluativo_ecoe(ecoe=str(ecoe.id), datatype="csv")
            full_path = os.path.join(file_path, file_name)
            with open(full_path, mode='rb') as file:  # b is important -> binary
                file_content = file.read()
            os.remove(full_path)

        return send_file(io.BytesIO(file_content),
                         download_name=file_name,
                         as_attachment=True)

    @ItemRoute.GET("/results-area", rel='results_by_area')
    def send_results_for_area(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if object_permissions.get("manage") is not True:
            raise Forbidden

        id_area = request.args.get('area')
        # Solo dígitos ASCII y como máximo 9: str.isdigit() acepta «²» e int() podría desbordar la columna
        if id_area is None or not re.fullmatch(r"[0-9]{1,9}", id_area):
            raise BadRequest(description="Falta el parámetro «area» o no es un identificador de área válido")
        if not Area.query.filter_by(id=int(id_area), id_ecoe=ecoe.id).first():
            raise NotFound(description="El área no existe en esta ECOE")

        with _statistics_errors("los resultados por área"):
            data_frame = get_results_for_area(id_area, str(ecoe.id))
            # Un área sin preguntas devuelve un DataFrame vacío: lista vacía
            return data_frame.to_dict('records') if not data_frame.empty else []

    @ItemRoute.GET("/results/item-score", rel='items_score_by_ecoe')
    def send_items_score(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if object_permissions.get("manage") is not True:
            raise Forbidden

        with _statistics_errors("la puntuación por ítem"):
            questions_df = get_questions_data(ecoe.id)
            statistics_df = get_items_score(questions_df)
            return statistics_df.to_dict('records')

    @ItemRoute.GET("/results/report")
    def get_results_report(self, ecoe) -> fields.List(fields.Inline(JobResource)):
        # Only can get data if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if object_permissions.get("manage") is not True:
            raise Forbidden

        # Trabajo vigente de la ECOE, lo lanzara el usuario que lo lanzara
        item = self.manager.read(ecoe.id, source=Location.INSTANCES_ONLY)
        return Job.query.filter_by(id=item.id_job_reports)

    #Genera el trabajo y lo lanza en segundo plano
    @ItemRoute.POST("/results/report")
    def gen_results_report(self, ecoe) -> fields.Inline(JobResource):
        # Only can get data if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if object_permissions.get("manage") is not True:
            raise Forbidden

        if not ReportTemplate.query.filter_by(id_ecoe=ecoe.id).first():
            raise Conflict(description="La ECOE no tiene plantilla de informe")

        _job = current_user.launch_job(
            func=jobs_statistics.generate_reports,
            description="Generación de Notas ECOE = %s" % ecoe.name,
            id_ecoe=ecoe.id,
        )
        #We save the job.id into the database
        item = self.manager.read(ecoe.id, source=Location.INSTANCES_ONLY)
        self.manager.update(item, {"id_job_reports": _job.id})
        return _job

    @ItemRoute.GET("/results/variables")
    def get_variables(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if object_permissions.get("manage") is not True:
            raise Forbidden

        with _statistics_errors("las variables de resultados"):
            return get_variables(ecoe.id)

    @ItemRoute.GET("/configuration", rel="chronoSchema")
    def configuration(self, ecoe) -> fields.String():
        return ecoe.configuration

    @ItemRoute.POST("/start", rel="startChrono")
    def chrono_start(self, ecoe) -> fields.String():
        return ecoe.start()

    @ItemRoute.POST("/play", rel="playChrono")
    def chrono_play(self, ecoe) -> fields.String():
        return ecoe.play()

    @ItemRoute.POST("/pause", rel="pauseChrono")
    def chrono_pause(self, ecoe) -> fields.String():
        return ecoe.pause()

    @ItemRoute.POST("/abort", rel="abortChrono")
    def chrono_abort(self, ecoe) -> fields.String():
        return ecoe.abort()

    @ItemRoute.POST("/load", rel="loadChrono")
    def chrono_load(self, ecoe) -> fields.String():
        return ecoe.load_config()

    @ItemRoute.POST("/publish", rel="publish")    
    def publish(self, ecoe) -> fields.Inline("self"):
        item = self.manager.read(ecoe.id, source=Location.INSTANCES_ONLY)
        return self.manager.update(item, {"status": ECOEstatus.PUBLISHED})

    @ItemRoute.POST("/draft", rel="draft")
    def draft(self, ecoe) -> fields.Inline("self"):
        item = self.manager.read(ecoe.id, source=Location.INSTANCES_ONLY)

        # La comprobación de cronómetro activo vive en before_update_ecoe.
        return self.manager.update(item, {"status": ECOEstatus.DRAFT})

    @ItemRoute.POST("/loop", rel="loop")
    def loop(self, ecoe, loop: fields.Boolean()) -> fields.String():
        return ecoe.loop(loop)

    @Route.GET("/<int:id>", rel="self", attribute="instance")
    def read(self, id) -> fields.Inline("self"):
        return self.manager.read(id, source=Location.BOTH)

    @read.PATCH(rel="update", attribute="instance")
    def update(self, properties, id):
        item = self.manager.read(id, source=Location.INSTANCES_ONLY)
        updated_item = self.manager.update(item, properties)
        return updated_item

    update.response_schema = update.request_schema = fields.Inline(
        "self", patchable=True
    )

    @update.DELETE(rel="archive")
    def destroy(self, id):
        item = self.manager.read(id, source=Location.INSTANCES_ONLY)
        self.manager.update(item, {"status": ECOEstatus.ARCHIVED})
        return None, 204

    @Route.GET("/archive")
    def archive_instances(self, **kwargs):
        return self.manager.archive_instances(**kwargs)

    archive_instances.request_schema = archive_instances.response_schema = Instances()

    @Route.GET("/archive/<int:id>", rel="readArchived")
    def read_archive(self, id) -> fields.Inline("self"):
        return self.manager.read(id, source=Location.ARCHIVE_ONLY)

    @Route.POST("/archive/<int:id>/restore", rel="restoreFromArchive")
    def restore_from_archive(self, id) -> fields.Inline("self"):
        item = self.manager.read(id, source=Location.ARCHIVE_ONLY)
        return self.manager.update(item, {"status": ECOEstatus.DRAFT})


    @ItemRoute.POST("/stations/clone")
    def clone_stations(self, ecoe, stations: fields.List(fields.Integer)):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden

        from app.api.station import StationResource

        stations_to_clone = []
        for station in stations:
            try:
                s = StationResource.manager.read(station)
                stations_to_clone.append(s)

                station_ecoe = ECOE.query.get(s.id_ecoe)
                if station_ecoe.id_organization != current_user.id_organization:
                    raise Forbidden

            except ItemNotFound as e:
                raise NotFound(description=f"Estación con id {station} no encontrada")

        try:
            stations_to_clone.sort(key=lambda s: s.order, reverse=False)
            for station in stations_to_clone:
                ecoe.clone_station(station, True)
            
        except Exception as e:
            raise InternalServerError(description=str(e))

        return 'OK', 200
    
    @ItemRoute.GET("/export", rel="exportItem", description="export data to file")
    def export_ecoe(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden
        
        return ecoe.export()
    
    @ItemRoute.POST("/stations/import")
    def import_station(self, ecoe, name: fields.String(), order: fields.Integer(minimum=1), blocks: fields.Any(), children: fields.Any()):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden
        
        station = {
            "name": name,
            "order": order,
            "blocks": blocks,
            "children": children
        }

        try:
            ecoe.import_station(station, None, True)
        except KeyError as e:
            raise InternalServerError(description=f"Archivo corrupto. Propiedad {e} no encontrada en el archivo")
        except (SQLAlchemyError, Exception) as e:
            raise InternalServerError(description=str(e))

        return 'OK', 200
    
    @Route.POST("/import", rel="import", description="Import ECOE from file")
    def import_ecoe(self, areas: fields.Any(), stations: fields.Any(), shifts: fields.Any(), rounds: fields.Any(), stages: fields.Any()):
        object_permissions = self.manager.get_permissions_for_item(self)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden
        
        name = request.args.get("name")

        if not name or not name.strip():
            raise BadRequest(description=NOMBRE_ECOE_VACIO)
        
        ecoe = {
            "areas": areas,
            "stations": stations,
            "rounds": rounds,
            "shifts": shifts,
            "rounds": rounds,
            "stages": stages
        }

        try:
            ECOE.import_ecoe(ecoe, name)
        except (BadRequest, Conflict):
            raise
        except KeyError as e:
            raise InternalServerError(description=f"Archivo corrupto. Propiedad {e} no encontrada en el archivo")
        except (SQLAlchemyError, Exception) as e:
            raise InternalServerError(description=str(e))

        return 'OK', 200
    
    @ItemRoute.POST("/clone")
    def clone_ecoe(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(self)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden
        
        try:
            ECOE.clone_ecoe(ecoe)
        except (BadRequest, Conflict):
            raise
        except Exception as e:
            raise InternalServerError(description=str(e))
        
        return 'OK', 200

    @ItemRoute.GET("/planners/export")
    def export_planners(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden

        file_path = os.path.join(os.path.dirname(current_app.instance_path), current_app.config.get("DEFAULT_ARCHIVE_ROUTE"))
        file_name = f"PlanificadorAlumnos_ecoe_{ecoe.id}.xlsx"
        
        planners_df = get_students_planners(ecoe.id)

        planners_df.to_excel(file_path+"/"+file_name)

        with open(file_path + "/" + file_name, mode='rb') as file: # b is important -> binary
            fileContent = file.read(-1)

        os.remove(os.path.join(file_path, file_name))

        fichero_temporal=tempfile.TemporaryFile()
        
        fichero_temporal.write(fileContent)
        fichero_temporal.seek(0)

        return send_file(fichero_temporal,
                         download_name=file_name,
                         as_attachment=True)
    # Importing XLSX file data in order to add planners to DB
    @ItemRoute.POST("/planners/import")
    def import_planners(self, ecoe):
        object_permissions = self.manager.get_permissions_for_item(ecoe)
        if "manage" in object_permissions and object_permissions["manage"] is not True:
            raise Forbidden("No tienes permisos para gestionar este elemento.")

        file = request.files.get("file")
        if not file:
            request.files['file']
            if not file:
                raise BadRequest(description = "No se ha recibido archivo")
        import pandas as pd    
        try:
            df = pd.read_excel(file, engine="openpyxl")
            required_columns = {"dni", "shift_code", "round_code", "id_planner", "planner_order"}
            if not required_columns.issubset(df.columns):
                missing_cols = required_columns - set(df.columns)
                raise BadRequest(f"Columnas requeridas faltantes: {', '.join(missing_cols)}")
        except Exception as e:
            raise BadRequest(f"Error al leer el archivo Excel: {e}")
    
        planners_to_import = []
        errors = []
        n_rows_students=0
        n_rows_shift=0
        n_rows_round=0
        n_assigned_planner=0

        for index, row in df.iterrows():
            try:
                xlsx_data={
                    "shift_code": row["shift_code"],
                    "time_start": row["time_start"], # Idealmente, aquí se valida y convierte el formato de hora
                    "round_code": row["round_code"],
                    "name": row["name"],
                    "surnames": row["surnames"],
                    "dni": str(row["dni"]), # Convertimos a string para asegurar consistencia
                    "id_planner": int(row["id_planner"]), # Validamos que sea un entero
                    "planner_order": int(row["planner_order"]) # Validamos que sea un entero
                }

                if not all([xlsx_data["name"], xlsx_data["shift_code"], xlsx_data["round_code"], xlsx_data["id_planner"], xlsx_data["planner_order"]]):
                    raise ValueError("Las columnas 'name', 'surnames' y 'dni' no pueden estar vacías.")

                n_rows_students=get_student_rows_number (xlsx_data["dni"],ecoe.id)
                n_rows_shift=get_shift_rows_number (xlsx_data["shift_code"], ecoe.id)
                n_rows_round=get_round_rows_number (xlsx_data["round_code"], ecoe.id)

                n_assigned_planner=get_assigned_planners_rows_number(xlsx_data["id_planner"], xlsx_data["planner_order"], ecoe.id)

                if n_rows_students>0 and n_rows_shift>0 and n_rows_round>0 and n_assigned_planner==0:
                    planners_to_import.append(xlsx_data)
            except (KeyError, ValueError, TypeError) as e: # Agregamos el error a una lista para informar al usuario al final
                errors.append(f"Error en la fila {index + 2}: {e}") # +2 porque la indexación es 0 y la fila 1 es la cabecera

        bulk_import_planners(ecoe, planners_to_import)

        return "OK", 200
       
    
# Add permissions to manage to creator
@signals.before_create.connect_via(EcoeResource)
def before_create_ecoe(sender, item):
    if not item.organization:
        item.organization = current_user.organization

    if not item.user:
        item.user = current_user

    # Nombre único en la organización (activas y archivadas)
    ECOE.check_unique_name(item.name, item.organization.id)


# Update ECOE
@signals.before_update.connect_via(EcoeResource)
def before_update_ecoe(sender, item, changes):
    # Solo se valida si cambia el nombre: un PATCH que no lo toca no se bloquea
    if "name" in changes and changes["name"] != item.name:
        ECOE.check_unique_name(changes["name"], item.id_organization, exclude_id=item.id)

    if "status" in changes.keys():
        if changes["status"] == ECOEstatus.PUBLISHED:
            # Conexión rechazada y timeout (ChronoTimeout) = cronómetro inaccesible:
            # se puede publicar igualmente.
            try:
                item.load_config()
            except ChronoNotFound:
                pass
        elif changes["status"] in (ECOEstatus.DRAFT, ECOEstatus.ARCHIVED):
            # Antes de borrar la configuración: con rondas activas no se cambia
            # de estado (lanza Conflict, 409, sin tocar la ECOE ni el cronómetro).
            # Limitación asumida: hay una carrera entre esta comprobación y el cambio
            # de estado (el cronómetro puede arrancar entre ambas llamadas).
            if item.status == ECOEstatus.PUBLISHED and item.has_active_chrono():
                if changes["status"] == ECOEstatus.DRAFT:
                    msg = f"No se puede poner la ecoe {item.id} en borrador mientras hay un cronometro activo"
                else:
                    msg = f"No se puede archivar la ecoe {item.id} mientras hay un cronometro activo"
                raise Conflict(description=msg)
            # Igual: cronómetro inaccesible (rechazo o timeout) no impide pasar a
            # borrador o archivar.
            try:
                if item.chrono_token:
                    item.delete_config()
            except ChronoNotFound:
                pass
            except BackendConflict as exc:
                logger.warning(
                    "Chrono backend conflict while deleting config for ECOE %s on status %s: %s",
                    item.id,
                    changes["status"],
                    exc,
                )
