from math import ceil

import pandas as pd
from sqlalchemy import text

from app.model import db


def _read(query: str, **params) -> pd.DataFrame:
    return pd.read_sql(text(query), db.engine, params=params)


def get_students(id_ecoe) -> pd.DataFrame:
    return _read("SELECT s.id, s.name, s.surnames, s.dni FROM student s WHERE s.id_ecoe = :ecoe",
                 ecoe=int(id_ecoe)).rename(columns={'id': 'id_student'})


def get_total_points(id_area) -> float:
    df = _read("SELECT q.max_points FROM question q WHERE q.id_area = :area", area=int(id_area))
    return df['max_points'].sum() if not df.empty else 0


def get_answer(id_area, id_ecoe) -> pd.DataFrame:
    df_all_students = get_students(id_ecoe)
    df_answers = _read("SELECT a.id_student, a.points FROM answer a, question q "
                       "WHERE a.id_question = q.id AND q.id_area = :area", area=int(id_area))
    df_answering_students = df_answers.groupby("id_student", as_index=False).sum()
    # Sin respuestas la columna llega con tipo object: se iguala al de los estudiantes para poder unir.
    df_answering_students['id_student'] = df_answering_students['id_student'].astype(df_all_students['id_student'].dtype)
    df_alumnos = pd.merge(left=df_all_students, right=df_answering_students, how='left', on=['id_student'])
    df_alumnos['points'] = df_alumnos['points'].fillna(0)
    return df_alumnos


def get_results_for_area(area, ecoe) -> pd.DataFrame:
    """Resultados de los estudiantes en un área. Un área sin preguntas o una ECOE sin estudiantes devuelven un DataFrame vacío."""
    total_points = get_total_points(area)
    # Si total_points = 0 no hay preguntas en esta área: no puede producir información útil.
    if not total_points:
        return pd.DataFrame()
    df_answer_area = get_answer(area, ecoe).assign(total_points=total_points)
    if df_answer_area.empty:
        return pd.DataFrame()

    # punt:: Porcentaje de acierto
    df_answer_area = df_answer_area.assign(punt=df_answer_area['points'] / total_points * 100)
    # pos:: Posición en el orden por área de los estudiantes
    df_answer_area['pos'] = df_answer_area['points'].rank(method='min', ascending=False)
    # med:: Mediana de puntuación
    df_answer_area = df_answer_area.assign(med=df_answer_area['punt'].median())
    # perc:: Percentil de la columna punt
    df_answer_area['perc'] = df_answer_area['points'].rank(pct=True).map(lambda x: ceil(x * 10) * 10)

    return df_answer_area.loc[:, ['id_student', 'punt', 'pos', 'med', 'perc']]


def get_areas_list(id_ecoe) -> list:
    df_areas = _read("SELECT a.id, a.name FROM area a JOIN question q ON a.id = q.id_area "
                     "WHERE a.id_ecoe = :ecoe GROUP BY a.id, a.name", ecoe=int(id_ecoe))
    return df_areas.values.tolist()


def results_by_area(idecoe) -> pd.DataFrame:
    """Una fila por estudiante y las columnas de cada área con preguntas. Sin áreas, solo `id_student`."""
    lista_df = []
    for id_area, name in get_areas_list(idecoe):
        aux = get_results_for_area(area=str(id_area), ecoe=idecoe)
        # Un área sin preguntas no aporta datos: se ignora.
        if not aux.empty:
            lista_df.append(aux.rename(columns={'punt': 'punt_{}'.format(name), 'pos': 'pos_{}'.format(name),
                                                'med': 'med_{}'.format(name), 'perc': 'perc_{}'.format(name)}))
    if not lista_df:
        return get_students(idecoe).loc[:, ['id_student']]
    df_total = lista_df.pop(0)
    for df_parcial in lista_df:
        df_total = pd.merge(left=df_total, right=df_parcial, on=['id_student'])
    return df_total
