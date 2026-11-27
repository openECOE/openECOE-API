import io

import pandas as pd
from sqlalchemy import text

from app.model import db


def get_students_planners(ecoe_id: int) -> pd.DataFrame:
    query = text("""SELECT sh.shift_code, sh.time_start, r.round_code,
            e.name, e.surnames, e.dni, e.id_planner, e.planner_order
      FROM student e, planner p, round r, shift sh
      WHERE e.id_planner = p.id
        AND p.id_round = r.id
        AND p.id_shift = sh.id
        AND e.id_ecoe = :ecoe_id
      ORDER BY e.id_planner ASC, e.planner_order ASC""")
    return pd.read_sql(query, db.engine, params={"ecoe_id": ecoe_id})


def _neutralize_formula(value):
    """Evita la inyección de fórmulas en Excel: prefija con ``'`` el texto que empieza por = + - @."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def planners_to_xlsx(ecoe_id: int) -> io.BytesIO:
    """Excel de planificadores de la ECOE generado en memoria (sin ficheros temporales)."""
    buffer = io.BytesIO()
    df = get_students_planners(ecoe_id)
    for column in ("shift_code", "round_code", "name", "surnames"):
        df[column] = df[column].map(_neutralize_formula)
    df.to_excel(buffer, engine="openpyxl")
    buffer.seek(0)
    return buffer
