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

from flask_potion import fields, signals
from flask_potion.routes import ItemRoute, Relation, Route

from app.api._mainresource import OpenECOEResource
from app.api.ecoe import EcoeChildResource
from werkzeug.exceptions import BadRequest

from app.model import db
from app.model.Question import Question
from app.model.Student import Answer, Student


class AnswerResource(OpenECOEResource):
    class Meta:
        name = "answers"
        model = Answer
        # El evaluador guarda respuestas con ``evaluate`` sobre la estación; estudiante y
        # pregunta se limitan a lo que ya puede leer.
        relation_scope = {"station": "evaluate", "student": None, "question": None}

        permissions = {
            "read": ["manage:station", "evaluate:station"],
            "create": "manage",
            "update": "manage",
            "delete": "manage",
            "manage": ["manage:station", "evaluate"],
            "evaluate": "evaluate:station",
        }

    class Schema:
        question = fields.ToOne("questions")
        student = fields.ToOne("students")
        station = fields.ToOne("stations")


def _check_answer_integrity(station, student, question):
    """La pregunta debe ser de la estación y el estudiante de su ECOE (400 si no)."""
    if station is None or student is None or question is None:
        return
    if question.id_station != station.id or student.id_ecoe != station.id_ecoe:
        db.session.rollback()
        raise BadRequest(description="La pregunta o el estudiante no corresponden a la estación")


@signals.before_create.connect_via(AnswerResource)
def before_create_answer(sender, item):
    _check_answer_integrity(item.station, item.student, item.question)


@signals.before_update.connect_via(AnswerResource)
def before_update_answer(sender, item, changes):
    _check_answer_integrity(
        changes.get("station", item.station),
        changes.get("student", item.student),
        changes.get("question", item.question),
    )


class StudentResource(EcoeChildResource):
    answers = Relation("answers", fields.Inline(AnswerResource))

    class Meta:
        name = "students"
        model = Student

    class Schema:
        ecoe = fields.ToOne("ecoes")
        planner = fields.ToOne("planners", nullable=True)

    @ItemRoute.GET("/answers/all", response_schema=AnswerResource.schema)
    def get_all_answers(self, student) -> fields.ToMany(AnswerResource):
        from app.api.station import StationResource

        _permissions = StationResource.manager.get_permissions_for_item
        _answers = [
            a for a in student.answers
            if a.id_station is not None
            and a.station is not None
            and _permissions(a.station).get("evaluate") is True
        ]

        headers = {"X-Total-Count": len(_answers)}

        return _answers, 200, headers

    @Route.GET(
        "/<int:student>/answers/station/<int:station>",
        response_schema=AnswerResource.schema,
    )
    def get_all_answers_station(
        self, student, station
    ) -> fields.ToMany(AnswerResource):
        from app.api.station import StationResource
        from werkzeug.exceptions import Forbidden

        _station = StationResource.manager.read(station)
        if StationResource.manager.get_permissions_for_item(_station).get("evaluate") is not True:
            raise Forbidden
        _answers = (
            Answer.query.join(Question)
            .filter(Question.id_station == station)
            .filter(Answer.id_student == student)
            .all()
        )

        headers = {"X-Total-Count": len(_answers)}

        return _answers, 200, headers


@signals.before_update.connect_via(StudentResource)
def before_update_planner(sender, item, changes):
    if "planner" in changes.keys():
        # Reorder students from old planner
        if item.planner and item.planner_order:
            # If the item has another planner reorder the old planner students
            old_planner_students = (
                Student.query.filter(Student.id_planner == item.planner.id)
                .filter(Student.id != item.id)
                .filter(Student.planner_order > item.planner_order)
                .order_by(Student.planner_order)
                .all()
            )

            for order, student in enumerate(old_planner_students):
                student.planner_order = order + item.planner_order
