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

from app.model import Organization
import os

from flask import Blueprint, current_app, jsonify

bp = Blueprint('status', __name__)


def get_version_info():
    """Versión, commit y fecha de compilación de la imagen (variables de entorno fijadas en el Dockerfile)."""
    return {
        "component": "api",
        "version": os.environ.get("OPENECOE_VERSION", "develop"),
        "commit": os.environ.get("OPENECOE_COMMIT", "-"),
        "build_date": os.environ.get("OPENECOE_BUILD_DATE", "-"),
    }


@bp.route("/version")
def version():
    response = jsonify(get_version_info())
    response.headers["Cache-Control"] = "no-store"
    return response


#http://127.0.0.1:5000/status para acceder a esta ruta
@bp.route("/")
def status():
    try:
        yo = Organization.query.first()
        if yo is not None:
            return "ok"
        current_app.logger.error("Fallo al comprobar el estado: no hay ninguna organización")
    except Exception:
        current_app.logger.exception("Fallo al comprobar el estado")
    response = jsonify({"message": "Error al comprobar el estado", "status": 503})
    response.status_code = 503
    return response
