"""Borrado definitivo de una ECOE y de todo lo suyo.

Los modelos no tienen ``cascade`` ni ``ondelete``: se borra explícitamente, de las hojas a la ECOE, con
consultas ``DELETE`` en bloque y en una sola transacción (todo o nada).
"""
import logging
import os
import shutil

from flask import current_app
from werkzeug.exceptions import Conflict, NotFound
from sqlalchemy import delete, func, or_, select, text, update

from app.model import db
from app.model.Area import Area
from app.model.ECOE import ECOE, ECOEstatus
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

NO_ARCHIVADA = "Solo se puede borrar una ECOE archivada"
TRABAJO_EN_CURSO = "La ECOE tiene un trabajo en curso; espera a que termine"


def sufijos_nombre_job(id_ecoe):
    """Finales de nombre de los trabajos que la ECOE lanza (``User.launch_job`` los nombra ``funcion(args)``)."""
    return [
        "generate_reports(id_ecoe=%d)" % id_ecoe,
        "get_ecoe_data_csv(ecoe_id=%d)" % id_ecoe,
        "export_data(id_ecoe=%d)" % id_ecoe,
    ]


def jobs_de_la_ecoe(ecoe):
    """Trabajos de la ECOE: los que enlaza y los que la nombran. Sin los que otra ECOE u organización enlaza."""
    # autoescape: ``_`` y ``%`` del nombre se comparan literalmente, no como comodines.
    condiciones = [Job.name.endswith(sufijo, autoescape=True) for sufijo in sufijos_nombre_job(ecoe.id)]
    ids = [i for i in (ecoe.id_job_reports, ecoe.id_job_csv) if i]
    if ids:
        condiciones.append(Job.id.in_(ids))
    jobs = Job.query.filter(or_(*condiciones)).all()

    ajenos = set()
    for columna in (ECOE.id_job_reports, ECOE.id_job_csv):
        ajenos.update(i for (i,) in db.session.query(columna).filter(ECOE.id != ecoe.id, columna.isnot(None)))
    ajenos.update(i for (i,) in db.session.query(Organization.id_job_csv).filter(Organization.id_job_csv.isnot(None)))
    return [j for j in jobs if j.id not in ajenos]


def _horas_limite():
    return int(current_app.config.get("JOB_TIMEOUT_HOURS", 24))


def _ids_muertos(jobs):
    """Ids de los trabajos sin terminar que se dan por muertos: ``created`` nulo o de hace más del umbral.

    La hora se compara en la base de datos (``func.now()``), el mismo reloj que escribe ``created``.
    """
    pendientes = [j.id for j in jobs if not j.complete]
    if not pendientes:
        return set()
    limite = func.timestampadd(text("HOUR"), -_horas_limite(), func.now())
    filas = db.session.query(Job.id).filter(
        Job.id.in_(pendientes), or_(Job.created.is_(None), Job.created < limite))
    return {i for (i,) in filas}


def trabajos_vivos_y_muertos(ecoe):
    """(trabajos de la ECOE sin terminar que aún bloquean, ids de los muertos)."""
    jobs = jobs_de_la_ecoe(ecoe)
    muertos = _ids_muertos(jobs)
    return [j for j in jobs if not j.complete and j.id not in muertos], muertos


def hay_trabajo_en_curso(ecoe):
    return bool(trabajos_vivos_y_muertos(ecoe)[0])


def _ejecutar(consulta):
    db.session.execute(consulta, execution_options={"synchronize_session": False})


def _borrar_estaciones(id_ecoe):
    """Las hijas primero (``id_parent_station``): de la más profunda a la raíz.

    Si hay un ciclo (o una rama que acaba en uno), se rompe poniendo ``id_parent_station`` a NULL
    en esas estaciones y se borran todas juntas.
    """
    filas = db.session.execute(select(Station.id, Station.id_parent_station).where(Station.id_ecoe == id_ecoe)).all()
    padre = {i: p for i, p in filas}

    def profundidad(i):
        n = 0
        while padre.get(i) in padre:
            i = padre[i]
            n += 1
            if n > len(padre):
                return None
        return n

    por_nivel, en_ciclo = {}, []
    for i in padre:
        nivel = profundidad(i)
        if nivel is None:
            en_ciclo.append(i)
        else:
            por_nivel.setdefault(nivel, []).append(i)
    if en_ciclo:
        logger.warning("ECOE %s: estaciones con ciclo en id_parent_station, se rompe para borrarlas: %s", id_ecoe, en_ciclo)
        _ejecutar(update(Station).where(Station.id.in_(en_ciclo)).values(id_parent_station=None))
        _ejecutar(delete(Station).where(Station.id.in_(en_ciclo)))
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
    # Solo si sigue archivada: si no, se deshace todo (``borrar_ecoe`` lo convierte en 409).
    borradas = db.session.execute(
        delete(ECOE).where(ECOE.id == id_ecoe, ECOE.status == ECOEstatus.ARCHIVED),
        execution_options={"synchronize_session": False},
    ).rowcount
    if borradas != 1:
        raise Conflict(description=NO_ARCHIVADA)


def _dentro(archivo, ruta):
    """``ruta`` resuelta (enlaces simbólicos, ``..``) queda dentro de ``archivo``, sin ser el propio directorio."""
    real_archivo, real = os.path.realpath(archivo), os.path.realpath(ruta)
    try:
        return real != real_archivo and os.path.commonpath([real_archivo, real]) == real_archivo
    except ValueError:
        return False


def _borrar_ruta(archivo, nombre, id_ecoe, directorio=False):
    """Borra ``archivo/nombre`` si queda dentro de ``archivo``. Si no existe no es un error; un fallo se registra."""
    ruta = os.path.join(archivo, nombre)
    if not _dentro(archivo, ruta):
        logger.warning("ECOE %s: %s queda fuera del directorio de archivo %s; no se borra", id_ecoe, nombre, archivo)
        return
    real = os.path.realpath(ruta)
    try:
        if directorio:
            shutil.rmtree(real)
        else:
            os.remove(real)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("No se pudo borrar %s de la ECOE %s: %s", nombre, id_ecoe, exc)


def _borrar_ficheros(id_ecoe, ficheros_jobs):
    """``ficheros_jobs``: pares (nombre del trabajo, fichero)."""
    archivo = os.path.join(os.path.dirname(current_app.instance_path), current_app.config.get("DEFAULT_ARCHIVE_ROUTE"))
    for nombre_job, fichero in ficheros_jobs:
        _borrar_ruta(archivo, fichero, id_ecoe)
        # export_data deja también el .csv (con datos de estudiantes) junto al .zip que guarda el trabajo.
        if "export_data(" in (nombre_job or "") and fichero.lower().endswith(".zip"):
            _borrar_ruta(archivo, fichero[:-4] + ".csv", id_ecoe)
    for nombre in ("grades-ecoe%d.zip" % id_ecoe, "ecoe_%d_data.csv" % id_ecoe):
        _borrar_ruta(archivo, nombre, id_ecoe)
    _borrar_ruta(archivo, "ecoe-%d" % id_ecoe, id_ecoe, directorio=True)


def _borrar_cronometro(id_ecoe, token):
    """Pide al cronómetro que borre la configuración y el estado de las rondas. Un fallo solo se registra."""
    if not token:
        return
    try:
        # ECOE suelta: la fila ya no existe, y delete_config solo usa ``id`` y ``chrono_token``.
        ECOE(id=id_ecoe, chrono_token=token).delete_config()
    except Exception as exc:
        logger.warning("No se pudo borrar la configuración del cronómetro de la ECOE %s: %s", id_ecoe, exc)


def _bloquear_ecoe(id_ecoe):
    """ECOE con la fila bloqueada (``SELECT … FOR UPDATE``) y su estado al día."""
    ecoe = ECOE.query.filter(ECOE.id == id_ecoe).with_for_update().populate_existing().first()
    if ecoe is None:
        raise NotFound(description="ECOE no encontrada")
    return ecoe


def _comprobar_borrable(ecoe):
    if ecoe.status != ECOEstatus.ARCHIVED:
        raise Conflict(description=NO_ARCHIVADA)
    if hay_trabajo_en_curso(ecoe):
        raise Conflict(description=TRABAJO_EN_CURSO)


def borrar_ecoe(ecoe, usuario):
    """Borra la ECOE y todo lo suyo en una transacción; después, ficheros y cronómetro (solo se registran).

    Bloquea la fila de la ECOE y comprueba dentro de la transacción que sigue archivada y sin trabajos en
    curso (409 si no); el ``DELETE`` final también filtra por estado. Todo o nada.
    """
    id_ecoe, id_usuario, correo = ecoe.id, usuario.id, usuario.email
    try:
        # Se cierra la transacción de lectura: la instantánea nueva empieza con el bloqueo.
        db.session.rollback()
        ecoe = _bloquear_ecoe(id_ecoe)
        id_ecoe, nombre, id_org, token = ecoe.id, ecoe.name, ecoe.id_organization, ecoe.chrono_token
        _comprobar_borrable(ecoe)
        jobs = jobs_de_la_ecoe(ecoe)
        muertos = len(_ids_muertos(jobs))
        ids_jobs = [j.id for j in jobs]
        ficheros = [(j.name, j.file) for j in jobs if j.file]
        _borrar_filas(id_ecoe)
        if ids_jobs:
            _ejecutar(delete(Job).where(Job.id.in_(ids_jobs)))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    logger.info(
        "ECOE %s «%s» (organización %s) borrada definitivamente por el usuario %s (%s); trabajos muertos descartados: %d",
        id_ecoe, nombre, id_org, id_usuario, correo, muertos,
    )
    _borrar_ficheros(id_ecoe, ficheros)
    _borrar_cronometro(id_ecoe, token)
