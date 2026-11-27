"""Importación de planificadores desde un Excel (.xlsx).

Todo se carga y se valida acotado a la ECOE indicada; si alguna fila es inválida no se
escribe nada (importación atómica).
"""
import io
import math
import re
import zipfile

import pandas as pd
from flask import current_app

from app.model import db
from app.model import Planner, Round, Shift, Student

REQUIRED_COLUMNS = ("dni", "shift_code", "round_code", "id_planner", "planner_order")
MAX_ERRORS = 100
MAX_PLANNER_ORDER = 100000
MAX_ZIP_ENTRIES = 1000
MAX_SHOWN_CHARS = 50


class PlannerImportError(Exception):
    """Error de importación: ``message`` genérico y, si procede, ``errors`` por fila."""

    def __init__(self, message: str, errors: list | None = None):
        super().__init__(message)
        self.message = message
        self.errors = errors or []


def _check_zip(content: bytes):
    """Rechaza antes de pandas los .xlsx que no son zip, descomprimen demasiado o tienen demasiadas entradas."""
    limit = current_app.config.get("IMPORT_MAX_UNCOMPRESSED_BYTES", 50 * 1024 * 1024)
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
    except Exception:
        raise PlannerImportError("El archivo no es un .xlsx válido.")
    if len(infos) > MAX_ZIP_ENTRIES:
        raise PlannerImportError("El archivo Excel contiene demasiadas partes internas.")
    if sum(i.file_size for i in infos) > limit:
        raise PlannerImportError("El contenido del archivo Excel es demasiado grande.")


def read_planners_file(content: bytes) -> pd.DataFrame:
    """Lee el Excel. Cualquier fallo de lectura sale con un mensaje genérico (sin rutas ni trazas)."""
    _check_zip(content)
    try:
        df = pd.read_excel(io.BytesIO(content), engine="openpyxl", dtype=str)
    except Exception:
        raise PlannerImportError("No se ha podido leer el archivo Excel. Comprueba que es un .xlsx válido.")

    max_rows = current_app.config.get("IMPORT_MAX_ROWS", 20000)
    if len(df) > max_rows:
        raise PlannerImportError("El archivo tiene demasiadas filas (máximo %d)." % max_rows)

    df.columns = [str(c).strip() for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise PlannerImportError("Faltan columnas obligatorias: %s." % ", ".join(missing))
    return df


def _short(value) -> str:
    """Valor del Excel recortado para copiarlo a un mensaje."""
    value = str(value)
    return value if len(value) <= MAX_SHOWN_CHARS else value[:MAX_SHOWN_CHARS] + "…"


def _text(value):
    """Texto limpio de una celda o ``None`` si está vacía (el ``0`` es un valor)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    value = str(value).strip()
    return value or None


def _unquote(value):
    """Quita el ``'`` inicial que la exportación añade ante ``=``, ``+``, ``-`` o ``@``; en otros casos no toca nada."""
    if value is not None and len(value) > 1 and value[0] == "'" and value[1] in "=+-@":
        return value[1:]
    return value


def _is_blank_row(raw) -> bool:
    """Estudiante sin plaza (como lo exporta la exportación): turno, ronda, id_planner y orden vacíos."""
    return all(_text(raw[c]) is None for c in ("shift_code", "round_code", "id_planner", "planner_order"))


def _non_negative_int(value):
    """Entero >= 0 desde el texto de la celda (admite ``3`` y ``3.0``); ``None`` si no lo es."""
    value = _text(value)
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    if not math.isfinite(number) or number != int(number) or number < 0:
        return None
    return int(number)


def _code(value):
    """Código de turno/ronda como texto; ``3.0`` (Excel numérico) equivale a ``3``."""
    value = _unquote(_text(value))
    if value is not None and re.fullmatch(r"\d+\.0+", value):
        value = value.split(".")[0]
    return value


def validate_planner_rows(df: pd.DataFrame, ecoe_id: int) -> list[dict]:
    """Valida todas las filas contra la ECOE ``ecoe_id``; devuelve las filas listas o lanza ``PlannerImportError``.

    El planificador es ``(turno, ronda)``; ``id_planner`` del fichero solo se valida como dato.
    """
    shifts = {s.shift_code: s.id for s in Shift.query.filter_by(id_ecoe=ecoe_id)}
    rounds = {r.round_code: r.id for r in Round.query.filter_by(id_ecoe=ecoe_id)}
    students = {}
    for student in Student.query.filter_by(id_ecoe=ecoe_id):
        students.setdefault(student.dni, student.id)

    # Plazas ya ocupadas en la BD: (turno, ronda, orden) -> ids de estudiantes de esta ECOE
    occupied = {}
    for student_id, id_shift, id_round, order in (
        db.session.query(Student.id, Planner.id_shift, Planner.id_round, Student.planner_order)
        .join(Planner, Student.id_planner == Planner.id)
        .filter(Student.id_ecoe == ecoe_id, Student.planner_order.isnot(None))
    ):
        occupied.setdefault((id_shift, id_round, order), set()).add(student_id)
    in_file = {students[d] for d in (_unquote(_text(r["dni"])) for _, r in df.iterrows() if not _is_blank_row(r))
               if d in students}

    rows, errors = [], []
    seen_slots, seen_dnis = {}, {}

    for index, raw in df.iterrows():
        row = int(index) + 2  # la fila 1 del Excel es la cabecera
        problems = []

        if _is_blank_row(raw):
            continue  # estudiante sin plaza: se ignora y no se modifica

        dni = _unquote(_text(raw["dni"]))
        shift_code = _code(raw["shift_code"])
        round_code = _code(raw["round_code"])
        id_planner = _non_negative_int(raw["id_planner"])
        planner_order = _non_negative_int(raw["planner_order"])

        if dni is None:
            problems.append("el DNI está vacío")
        elif dni not in students:
            problems.append("el DNI '%s' no existe en esta ECOE" % _short(dni))
        if shift_code is None:
            problems.append("el código de turno está vacío")
        elif shift_code not in shifts:
            problems.append("el turno '%s' no existe en esta ECOE" % _short(shift_code))
        if round_code is None:
            problems.append("el código de ronda está vacío")
        elif round_code not in rounds:
            problems.append("la ronda '%s' no existe en esta ECOE" % _short(round_code))
        if id_planner is None:
            problems.append("id_planner debe ser un número entero no negativo")
        if planner_order is None:
            problems.append("planner_order debe ser un número entero no negativo")
        elif planner_order > MAX_PLANNER_ORDER:
            problems.append("planner_order no puede superar %d" % MAX_PLANNER_ORDER)
            planner_order = None

        if planner_order is not None and shift_code in shifts and round_code in rounds:
            slot = (shifts[shift_code], rounds[round_code], planner_order)
            if slot in seen_slots:
                problems.append("repite el turno, la ronda y el orden de la fila %d" % seen_slots[slot])
            else:
                seen_slots[slot] = row
                if occupied.get(slot, set()) - in_file:
                    problems.append("el orden %d de ese turno y ronda ya está ocupado por otro estudiante "
                                    "que no está en el fichero" % planner_order)
        if dni is not None and dni in students:
            if dni in seen_dnis:
                problems.append("el DNI '%s' ya aparece en la fila %d" % (_short(dni), seen_dnis[dni]))
            else:
                seen_dnis[dni] = row

        if problems:
            joined = "; ".join(problems)
            errors.append({"row": row, "message": joined[0].upper() + joined[1:] + "."})
            continue

        rows.append({
            "student_id": students[dni],
            "id_shift": shifts[shift_code],
            "id_round": rounds[round_code],
            "planner_order": planner_order,
        })

    if errors:
        total = len(errors)
        raise PlannerImportError(
            "El archivo contiene errores; no se ha importado nada." + (
                " Se muestran los %d primeros." % MAX_ERRORS if total > MAX_ERRORS else ""),
            errors[:MAX_ERRORS],
        )
    return rows


def bulk_import_planners(ecoe_id: int, rows: list[dict]) -> int:
    """Asigna estudiantes a planificadores (turno, ronda) de la ECOE ``ecoe_id`` en una única transacción.

    El id del planificador lo asigna siempre la BD.
    """
    if not rows:
        return 0

    try:
        planners_map = {
            (p.id_shift, p.id_round): p
            for p in Planner.query.filter(
                Planner.id_shift.in_({r["id_shift"] for r in rows}),
                Planner.id_round.in_({r["id_round"] for r in rows}))
        }
        students = {s.id: s for s in Student.query.filter(
            Student.id_ecoe == ecoe_id, Student.id.in_({r["student_id"] for r in rows}))}

        for data in rows:
            key = (data["id_shift"], data["id_round"])
            planner = planners_map.get(key)
            if planner is None:
                planner = Planner(id_shift=data["id_shift"], id_round=data["id_round"])
                db.session.add(planner)
                db.session.flush()
                planners_map[key] = planner

            student = students[data["student_id"]]
            student.id_planner = planner.id
            student.planner_order = data["planner_order"]

        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return len(rows)
