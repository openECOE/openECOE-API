"""Importación de planificadores desde un Excel (.xlsx).

Todo se carga y se valida acotado a la ECOE indicada; si alguna fila es inválida no se
escribe nada (importación atómica).
"""
import io
import math
import re

import pandas as pd

from app.model import db
from app.model import Planner, Round, Shift, Student

REQUIRED_COLUMNS = ("dni", "shift_code", "round_code", "id_planner", "planner_order")
MAX_ERRORS = 100


class PlannerImportError(Exception):
    """Error de importación: ``message`` genérico y, si procede, ``errors`` por fila."""

    def __init__(self, message: str, errors: list | None = None):
        super().__init__(message)
        self.message = message
        self.errors = errors or []


def read_planners_file(content: bytes) -> pd.DataFrame:
    """Lee el Excel. Cualquier fallo de lectura sale con un mensaje genérico (sin rutas ni trazas)."""
    try:
        df = pd.read_excel(io.BytesIO(content), engine="openpyxl", dtype=str)
    except Exception:
        raise PlannerImportError("No se ha podido leer el archivo Excel. Comprueba que es un .xlsx válido.")

    df.columns = [str(c).strip() for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise PlannerImportError("Faltan columnas obligatorias: %s." % ", ".join(missing))
    return df


def _text(value):
    """Texto limpio de una celda o ``None`` si está vacía (el ``0`` es un valor)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    value = str(value).strip()
    return value or None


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
    value = _text(value)
    if value is not None and re.fullmatch(r"\d+\.0+", value):
        value = value.split(".")[0]
    return value


def validate_planner_rows(df: pd.DataFrame, ecoe_id: int) -> list[dict]:
    """Valida todas las filas contra la ECOE ``ecoe_id``; devuelve las filas listas o lanza ``PlannerImportError``."""
    shifts = {s.shift_code: s.id for s in Shift.query.filter_by(id_ecoe=ecoe_id)}
    rounds = {r.round_code: r.id for r in Round.query.filter_by(id_ecoe=ecoe_id)}
    students = {}
    for student in Student.query.filter_by(id_ecoe=ecoe_id):
        students.setdefault(student.dni, student.id)

    rows, errors = [], []
    seen_slots, seen_dnis = {}, {}

    def fail(row, message):
        errors.append({"row": row, "message": message})

    for index, raw in df.iterrows():
        row = int(index) + 2  # la fila 1 del Excel es la cabecera
        problems = []

        dni = _text(raw["dni"])
        shift_code = _code(raw["shift_code"])
        round_code = _code(raw["round_code"])
        id_planner = _non_negative_int(raw["id_planner"])
        planner_order = _non_negative_int(raw["planner_order"])

        if dni is None:
            problems.append("el DNI está vacío")
        elif dni not in students:
            problems.append("el DNI '%s' no existe en esta ECOE" % dni)
        if shift_code is None:
            problems.append("el código de turno está vacío")
        elif shift_code not in shifts:
            problems.append("el turno '%s' no existe en esta ECOE" % shift_code)
        if round_code is None:
            problems.append("el código de ronda está vacío")
        elif round_code not in rounds:
            problems.append("la ronda '%s' no existe en esta ECOE" % round_code)
        if id_planner is None:
            problems.append("id_planner debe ser un número entero no negativo")
        if planner_order is None:
            problems.append("planner_order debe ser un número entero no negativo")

        if id_planner is not None and planner_order is not None:
            slot = (id_planner, planner_order)
            if slot in seen_slots:
                problems.append("repite (id_planner, planner_order) = (%d, %d) de la fila %d"
                                % (id_planner, planner_order, seen_slots[slot]))
            else:
                seen_slots[slot] = row
        if dni is not None and dni in students:
            if dni in seen_dnis:
                problems.append("el DNI '%s' ya aparece en la fila %d" % (dni, seen_dnis[dni]))
            else:
                seen_dnis[dni] = row

        if problems:
            joined = "; ".join(problems)
            fail(row, joined[0].upper() + joined[1:] + ".")
            continue

        rows.append({
            "student_id": students[dni],
            "id_shift": shifts[shift_code],
            "id_round": rounds[round_code],
            "id_planner": id_planner,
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
    """Asigna estudiantes a planificadores de la ECOE ``ecoe_id`` en una única transacción."""
    if not rows:
        return 0

    try:
        shift_ids = {r["id_shift"] for r in rows}
        round_ids = {r["id_round"] for r in rows}
        planners_map = {
            (p.id_shift, p.id_round): p
            for p in Planner.query.filter(Planner.id_shift.in_(shift_ids), Planner.id_round.in_(round_ids))
        }
        proposed_ids = {r["id_planner"] for r in rows}
        taken_ids = {pid for (pid,) in db.session.query(Planner.id).filter(Planner.id.in_(proposed_ids))}
        students = {s.id: s for s in Student.query.filter(
            Student.id_ecoe == ecoe_id, Student.id.in_({r["student_id"] for r in rows}))}

        for data in rows:
            key = (data["id_shift"], data["id_round"])
            planner = planners_map.get(key)
            if planner is None:
                planner = Planner(id_shift=data["id_shift"], id_round=data["id_round"])
                # Se usa el id propuesto solo si está libre (puede ser de otra ECOE).
                if data["id_planner"] not in taken_ids and data["id_planner"] > 0:
                    planner.id = data["id_planner"]
                    taken_ids.add(data["id_planner"])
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
