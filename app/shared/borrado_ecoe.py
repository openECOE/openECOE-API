"""Borrado definitivo de una ECOE y de todo lo suyo.

Los modelos no tienen ``cascade`` ni ``ondelete``: se borra explícitamente, de las hojas a la ECOE, con
consultas ``DELETE`` en bloque y en una sola transacción (todo o nada).
"""
import logging
import os
import shutil

from flask import current_app
from sqlalchemy import delete, or_, select

from app.model import db
from app.model.Area import Area
from app.model.ECOE import ECOE
from app.model.Event import Event
from app.model.Job import Job
from app.model.Organization import Organization
from app.model.Planner import Planner
from app.model.Question import Block, Question
from app.model.ReportTemplate import ReportTemplate
from app.model.Round import Round
from app.model.Schedule import Schedule
from app.model.Shift import Shift
from app.model.Stage import Stage
from app.model.Station import Station
from app.model.Student import Answer, Student
from app.model.User import Permission

logger = logging.getLogger(__name__)


def patrones_nombre_job(id_ecoe):
    """Nombres de los trabajos que la ECOE lanza (``User.launch_job`` los nombra ``funcion(args)``)."""
    return [
        "%%generate_reports(id_ecoe=%d)" % id_ecoe,
        "%%get_ecoe_data_csv(ecoe_id=%d)" % id_ecoe,
        "%%export_data(id_ecoe=%d)" % id_ecoe,
    ]


def jobs_de_la_ecoe(ecoe):
    """Trabajos de la ECOE: los que enlaza y los que la nombran. Sin los que otra ECOE u organización enlaza."""
    condiciones = [Job.name.like(patron) for patron in patrones_nombre_job(ecoe.id)]
    ids = [i for i in (ecoe.id_job_reports, ecoe.id_job_csv) if i]
    if ids:
        condiciones.append(Job.id.in_(ids))
    jobs = Job.query.filter(or_(*condiciones)).all()

    ajenos = set()
    for columna in (ECOE.id_job_reports, ECOE.id_job_csv):
        ajenos.update(i for (i,) in db.session.query(columna).filter(ECOE.id != ecoe.id, columna.isnot(None)))
    ajenos.update(i for (i,) in db.session.query(Organization.id_job_csv).filter(Organization.id_job_csv.isnot(None)))
    return [j for j in jobs if j.id not in ajenos]


def hay_trabajo_en_curso(ecoe):
    return any(not j.complete for j in jobs_de_la_ecoe(ecoe))


def _ejecutar(consulta):
    db.session.execute(consulta, execution_options={"synchronize_session": False})


def _borrar_estaciones(id_ecoe):
    """Las hijas primero (``id_parent_station``): de la más profunda a la raíz."""
    filas = db.session.execute(select(Station.id, Station.id_parent_station).where(Station.id_ecoe == id_ecoe)).all()
    padre = {i: p for i, p in filas}

    def profundidad(i):
        n = 0
        while padre.get(i) in padre:
            i = padre[i]
            n += 1
        return n

    por_nivel = {}
    for i in padre:
        por_nivel.setdefault(profundidad(i), []).append(i)
    for nivel in sorted(por_nivel, reverse=True):
        _ejecutar(delete(Station).where(Station.id.in_(por_nivel[nivel])))


def _borrar_filas(id_ecoe):
    estaciones = select(Station.id).where(Station.id_ecoe == id_ecoe)
    estudiantes = select(Student.id).where(Student.id_ecoe == id_ecoe)
    preguntas = select(Question.id).where(Question.id_station.in_(estaciones))
    etapas = select(Stage.id).where(Stage.id_ecoe == id_ecoe)
    # MySQL no deja borrar de una tabla con una subconsulta sobre ella misma: se leen los ids antes.
    agendas = [i for (i,) in db.session.execute(select(Schedule.id).where(or_(
        Schedule.id_ecoe == id_ecoe, Schedule.id_stage.in_(etapas), Schedule.id_station.in_(estaciones))))]
    turnos = select(Shift.id).where(Shift.id_ecoe == id_ecoe)
    rondas = select(Round.id).where(Round.id_ecoe == id_ecoe)

    _ejecutar(delete(Answer).where(or_(
        Answer.id_student.in_(estudiantes), Answer.id_station.in_(estaciones), Answer.id_question.in_(preguntas))))
    _ejecutar(delete(Permission).where(or_(
        (Permission.object == "ecoes") & (Permission.id_object == id_ecoe),
        (Permission.object == "stations") & Permission.id_object.in_(estaciones))))
    _ejecutar(delete(Event).where(Event.id_schedule.in_(agendas)))
    _ejecutar(delete(Schedule).where(Schedule.id.in_(agendas)))
    _ejecutar(delete(Question).where(Question.id_station.in_(estaciones)))
    _ejecutar(delete(Block).where(Block.id_station.in_(estaciones)))
    _borrar_estaciones(id_ecoe)
    _ejecutar(delete(Area).where(Area.id_ecoe == id_ecoe))
    _ejecutar(delete(Stage).where(Stage.id_ecoe == id_ecoe))
    _ejecutar(delete(Student).where(Student.id_ecoe == id_ecoe))
    _ejecutar(delete(Planner).where(or_(Planner.id_shift.in_(turnos), Planner.id_round.in_(rondas))))
    _ejecutar(delete(Round).where(Round.id_ecoe == id_ecoe))
    _ejecutar(delete(Shift).where(Shift.id_ecoe == id_ecoe))
    _ejecutar(delete(ReportTemplate).where(ReportTemplate.id_ecoe == id_ecoe))
    _ejecutar(delete(ECOE).where(ECOE.id == id_ecoe))


def _borrar_ficheros(id_ecoe, ficheros_jobs):
    for fichero in ficheros_jobs:
        # Un Job suelto (sin sesión) basta: del_job_file solo usa ``file``.
        try:
            Job(file=fichero).del_job_file()
        except Exception as exc:
            logger.warning("No se pudo borrar el fichero %s del trabajo de la ECOE %s: %s", fichero, id_ecoe, exc)

    archivo = os.path.join(os.path.dirname(current_app.instance_path), current_app.config.get("DEFAULT_ARCHIVE_ROUTE"))
    for nombre in ("grades-ecoe%d.zip" % id_ecoe, "ecoe_%d_data.csv" % id_ecoe):
        try:
            os.remove(os.path.join(archivo, nombre))
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning("No se pudo borrar el fichero %s de la ECOE %s: %s", nombre, id_ecoe, exc)
    try:
        shutil.rmtree(os.path.join(archivo, "ecoe-%d" % id_ecoe))
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("No se pudo borrar el directorio ecoe-%d de la ECOE %s: %s", id_ecoe, id_ecoe, exc)


def _borrar_cronometro(id_ecoe, token):
    """Pide al cronómetro que borre la configuración y el estado de las rondas. Un fallo solo se registra."""
    if not token:
        return
    try:
        # ECOE suelta: la fila ya no existe, y delete_config solo usa ``id`` y ``chrono_token``.
        ECOE(id=id_ecoe, chrono_token=token).delete_config()
    except Exception as exc:
        logger.warning("No se pudo borrar la configuración del cronómetro de la ECOE %s: %s", id_ecoe, exc)


def borrar_ecoe(ecoe, usuario):
    """Borra la ECOE y todo lo suyo en una transacción; después, ficheros y cronómetro (solo se registran)."""
    id_ecoe, nombre, id_org, token = ecoe.id, ecoe.name, ecoe.id_organization, ecoe.chrono_token
    jobs = jobs_de_la_ecoe(ecoe)
    ids_jobs = [j.id for j in jobs]
    ficheros = [j.file for j in jobs if j.file]
    try:
        _borrar_filas(id_ecoe)
        if ids_jobs:
            _ejecutar(delete(Job).where(Job.id.in_(ids_jobs)))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    logger.info(
        "ECOE %s «%s» (organización %s) borrada definitivamente por el usuario %s (%s)",
        id_ecoe, nombre, id_org, usuario.id, usuario.email,
    )
    _borrar_ficheros(id_ecoe, ficheros)
    _borrar_cronometro(id_ecoe, token)
