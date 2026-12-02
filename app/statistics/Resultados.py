from collections import defaultdict
import pandas as pd
from app.model import db
from math import ceil
from sqlalchemy import text
from app.statistics.ResultsForArea import results_by_area

def _read(query, **params):
    return pd.read_sql(text(query), db.engine, params=params)

def preguntas(id_ecoe):
    return _read("SELECT q.* FROM question q, station s WHERE q.id_station = s.id AND s.id_ecoe = :ecoe", ecoe=int(id_ecoe))

def estudiantes(id_ecoe):
    return _read("SELECT * FROM student WHERE id_ecoe = :ecoe", ecoe=int(id_ecoe))

BASE_COLUMNS = ['id_student', 'name', 'surnames', 'dni', 'points', 'absolute_score', 'relative_score',
                'punt_total', 'pos_total', 'med_total', 'perc_total']


def get_results_for_area_total(ecoe):
    """Resultados globales por estudiante. Sin estudiantes devuelve un DataFrame vacío; sin preguntas, todo a cero."""
    df_question = preguntas(ecoe)
    df_student = estudiantes(ecoe).loc[:, ['id']].rename(columns={'id': 'id_student'})
    if df_student.empty:
        return pd.DataFrame()

    df_points = _read("SELECT a.id_student, a.points FROM answer a, station s "
                      "WHERE a.id_station = s.id AND s.id_ecoe = :ecoe", ecoe=int(ecoe))
    df_points['id_student'] = df_points['id_student'].astype(df_student['id_student'].dtype)
    df_answer = pd.merge(left=df_student, right=df_points, how='left', on=['id_student'])
    df_answer['points'] = df_answer['points'].fillna(0)
    df_answer = df_answer.groupby("id_student", as_index=False).sum()

    # NOTA ABSOLUTA, sumamos los puntos de las preguntas que hay en toda la ECOE
    total_points = df_question['max_points'].sum() if not df_question.empty else 0
    df_answer = df_answer.assign(absolute_score=total_points)
    # NOTA RELATIVA, en función de la puntuación máxima sacada por un estudiante
    df_answer = df_answer.assign(relative_score=df_answer['points'].max())

    # punt:: Puntuación del estudiante (0 si la ECOE no tiene preguntas)
    df_answer['punt'] = df_answer['points'] / total_points * 100 if total_points else 0.0
    # pos:: Orden segun las notas
    df_answer['pos'] = df_answer['points'].rank(method='min', ascending=False)
    # med:: Mediana de puntuación
    df_answer = df_answer.assign(med=df_answer['points'].median())
    # perc:: Percentil de la columna punt
    df_answer['perc'] = df_answer['points'].rank(pct=True).map(lambda x: ceil(x * 10) * 10)

    df_answer['max_points'] = total_points
    return df_answer


def _ratio(numerator, denominator):
    """Cociente que da 0 en vez de inf/NaN si el denominador es 0."""
    return numerator / denominator if denominator else numerator * 0.0


def resultados_evaluativo_ecoe(ecoe, datatype="dict"):
    """Resultados de la ECOE como lista de dicts (`dict`) o como CSV en el directorio de archivos (`csv`, devuelve el nombre).

    Sin estudiantes o sin respuestas devuelve resultados vacíos o a cero. Los errores inesperados se propagan.
    """
    df_answer = get_results_for_area_total(ecoe)
    df_student = estudiantes(ecoe).loc[:, ['id', 'name', 'surnames', 'dni']]

    values_to_round = {'absolute_score': 3, 'relative_score': 3}

    if datatype == "dict":
        if df_answer.empty:
            return []
        df_final = pd.merge(left=df_student.rename(columns={'id': 'id_student'}),
                            right=df_answer, on=['id_student']).set_index('id_student', drop=False)
        df_final = df_final.loc[
            :, ['id_student', 'dni', 'name', 'surnames', 'points', 'absolute_score', 'relative_score', 'pos', 'med',
                'perc', 'max_points']].rename(columns={'med': 'median'}).round(values_to_round)

        dd = defaultdict(list)
        return df_final.to_dict('records', into=dd)

    if datatype != "csv":
        raise ValueError("Tipo de resultado no soportado: %s" % datatype)

    if df_answer.empty:
        df_final = pd.DataFrame(columns=BASE_COLUMNS)
    else:
        df_final = pd.merge(left=df_student.rename(columns={'id': 'id_student'}),
                            right=df_answer, on=['id_student']).set_index('id_student', drop=False)
        df_final = df_final.rename(columns={'punt': 'punt_total', 'pos': 'pos_total', 'med': 'med_total',
                                            'perc': 'perc_total'})
        # Hace falta acabar los cálculos que no va a realizar el front si exportamos a fichero
        absolute = df_answer['absolute_score'].values[0]
        df_final['med_total'] = _ratio(df_answer['med'].values[0], absolute) * 100
        df_final['absolute_score'] = _ratio(df_final['points'], absolute) * 10
        df_final['relative_score'] = _ratio(df_final['points'], df_answer['relative_score'].values[0]) * 10

        df_final = df_final.reindex(columns=BASE_COLUMNS)
        df_areas = results_by_area(ecoe)
        df_final = pd.merge(left=df_final.reset_index(drop=True), right=df_areas.reset_index(drop=True), on=['id_student'])

        listacolumnas = list(df_final.columns.values)
        del listacolumnas[0:7]  # las siete primeras columnas no son de áreas ni se redondean aquí

        for indice, cadena in enumerate(listacolumnas):
            if (indice % 2) == 0:
                values_to_round[cadena] = 2
            if (indice % 4) == 1:
                df_final[cadena] = df_final[cadena].astype(int)

        df_final = df_final.round(values_to_round)

    import os
    from flask import current_app

    filename = "resultados_ecoe_" + str(ecoe) + "." + datatype
    _archiveroute = os.path.join(os.path.dirname(current_app.instance_path), current_app.config.get("DEFAULT_ARCHIVE_ROUTE"))
    absolutefilepath = os.path.join(_archiveroute, filename)
    df_final.to_csv(absolutefilepath, index=False, encoding='utf_8_sig', sep=';', quoting=1, decimal=',')
    return filename
