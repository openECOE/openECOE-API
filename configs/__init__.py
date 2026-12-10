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

import os
from ast import literal_eval

from dotenv import load_dotenv

import urllib.parse

basedir = os.path.abspath(os.path.dirname(__file__))




# Default configuration
os.environ.setdefault("OPENECOE_SECRET", "111111111111111111111")
os.environ.setdefault("OPENECOE_DB_HOST", "localhost")
os.environ.setdefault("OPENECOE_DB_PORT", "3306")
os.environ.setdefault("OPENECOE_DB_USER", "openecoe")
os.environ.setdefault("OPENECOE_DB_PASSWORD", "openecoe_pass")
os.environ.setdefault("OPENECOE_DB_NAME", "openECOE")
os.environ.setdefault("OPENECOE_DB_PARAMS", "")

os.environ.setdefault("OPENECOE_REDIS_HOST", "redis")
os.environ.setdefault("OPENECOE_REDIS_PORT", "6379")
os.environ.setdefault("OPENECOE_REDIS_DB", "0")
os.environ.setdefault("OPENECOE_REDIS_DB", "0")
os.environ.setdefault("OPENECOE_REDIS_USER", "")
os.environ.setdefault("OPENECOE_REDIS_PASSWORD", "")
os.environ.setdefault("OPENECOE_REDIS_TLS", "False")

os.environ.setdefault("SERVER_NAME", "localhost")

# Debug configuration
os.environ.setdefault("BCRYPT_LOG_ROUNDS", "10")
os.environ.setdefault("DEBUG", "False")
os.environ.setdefault("TESTING", "False")
os.environ.setdefault("LOG_TO_STDOUT", "False")
os.environ.setdefault("SQLALCHEMY_TRACK_MODIFICATIONS", "False")
os.environ.setdefault("API_AUTH", "True")
os.environ.setdefault("SQLALCHEMY_ECHO", "False")

envpath = os.path.join(basedir, ".env")

load_dotenv(dotenv_path=envpath, override=True)


class BaseConfig:
    """Base configuration."""
    SECRET_KEY = os.environ.get("OPENECOE_SECRET")
    BCRYPT_LOG_ROUNDS = literal_eval(os.environ.get("BCRYPT_LOG_ROUNDS"))
    DEBUG = literal_eval(os.environ.get("DEBUG"))
    TESTING = literal_eval(os.environ.get("TESTING"))
    LOG_TO_STDOUT = literal_eval(os.environ.get("LOG_TO_STDOUT"))
    API_AUTH = literal_eval(os.environ.get("API_AUTH"))
    CORS_EXPOSE_HEADERS = "x-total-count"
    EXPORT_FILE_TYPES = ["csv", "tsv", "csvz", "tsvz", "xls", "xlsx", "xlsm", "ods"]
    DEFAULT_EXPORT_FILE_TYPE = "csv"
    # Directorio de los ficheros que generan los trabajos (exportaciones, informes). Relativo al código o absoluto.
    DEFAULT_ARCHIVE_ROUTE = os.environ.get("OPENECOE_ARCHIVE_DIR", "archive")
    # Tamaño máximo (bytes) de los Excel de importación, por ejemplo planificadores (por defecto, 5 MB).
    IMPORT_MAX_BYTES = int(os.environ.get("OPENECOE_IMPORT_MAX_BYTES", str(5 * 1024 * 1024)))
    # Límites del .xlsx de importación: bytes descomprimidos (por defecto, 50 MB) y filas (por defecto, 20000).
    IMPORT_MAX_UNCOMPRESSED_BYTES = int(os.environ.get("OPENECOE_IMPORT_MAX_UNCOMPRESSED_BYTES", str(50 * 1024 * 1024)))
    IMPORT_MAX_ROWS = int(os.environ.get("OPENECOE_IMPORT_MAX_ROWS", "20000"))
    # Horas tras las que un trabajo sin terminar se da por muerto y no bloquea el borrado de la ECOE (por defecto, 24).
    JOB_TIMEOUT_HOURS = int(os.environ.get("OPENECOE_JOB_TIMEOUT_HOURS", "24"))
    DEFAULT_TEMPLATE_ROUTE = "template"
    # Cronómetro: en la misma máquina o contenedor (one-for-all) o en otro (OPENECOE_CHRONO_URL).
    CHRONO_ROUTE = os.environ.get("OPENECOE_CHRONO_URL", "http://localhost:5001")
    # Segundos máximos de espera de lectura al cronómetro (la conexión espera 3 s).
    CHRONO_TIMEOUT = float(os.environ.get("OPENECOE_CHRONO_TIMEOUT", "10"))
    
    
    """Potion configuration."""
    POTION_DEFAULT_PER_PAGE = 50
    POTION_MAX_PER_PAGE = 200
    
    """SQLAlchemy config"""
    OPENECOE_DB_HOST = os.environ.get("OPENECOE_DB_HOST")
    OPENECOE_DB_PORT = os.environ.get("OPENECOE_DB_PORT")
    OPENECOE_DB_USER = os.environ.get("OPENECOE_DB_USER")
    OPENECOE_DB_PASSWORD = os.environ.get("OPENECOE_DB_PASSWORD")
    OPENECOE_DB_NAME = os.environ.get("OPENECOE_DB_NAME")
    OPENECOE_DB_PARAMS = os.environ.get("OPENECOE_DB_PARAMS")
    
    SQLALCHEMY_DATABASE_URI = f"mysql+pymysql://{OPENECOE_DB_USER}:{OPENECOE_DB_PASSWORD}@{OPENECOE_DB_HOST}:{OPENECOE_DB_PORT}/{OPENECOE_DB_NAME}{OPENECOE_DB_PARAMS}"
    SQLALCHEMY_TRACK_MODIFICATIONS = literal_eval(
        os.environ.get("SQLALCHEMY_TRACK_MODIFICATIONS")
    )
    SQLALCHEMY_ECHO = literal_eval(
        os.environ.get("SQLALCHEMY_ECHO")
    )
    # Comprueba la conexión antes de usarla y la renueva antes del wait_timeout de MySQL.
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 3600}

    """Redis configuration"""
    OPENECOE_REDIS_HOST = os.environ.get("OPENECOE_REDIS_HOST")
    OPENECOE_REDIS_PORT = os.environ.get("OPENECOE_REDIS_PORT")
    OPENECOE_REDIS_DB = os.environ.get("OPENECOE_REDIS_DB")
    OPENECOE_REDIS_USER = urllib.parse.quote(os.environ.get("OPENECOE_REDIS_USER"))
    OPENECOE_REDIS_PASSWORD = urllib.parse.quote(os.environ.get("OPENECOE_REDIS_PASSWORD")) or None
    OPENECOE_REDIS_TLS = literal_eval(os.environ.get("OPENECOE_REDIS_TLS"))

    REDIS_URL_SCHEMA = "rediss" if OPENECOE_REDIS_TLS else "redis"
    
    if OPENECOE_REDIS_PASSWORD:
        RQ_REDIS_URL = f"{REDIS_URL_SCHEMA}://{OPENECOE_REDIS_USER}:{OPENECOE_REDIS_PASSWORD}@{OPENECOE_REDIS_HOST}:{OPENECOE_REDIS_PORT}/{OPENECOE_REDIS_DB}"
    else:
        RQ_REDIS_URL = f"{REDIS_URL_SCHEMA}://{OPENECOE_REDIS_HOST}:{OPENECOE_REDIS_PORT}/{OPENECOE_REDIS_DB}"

    RQ_DEFAULT_QUEUE = "openecoe_jobs"
    RQ_QUEUES = ["openecoe_jobs"]

class TestConfig(BaseConfig):
    """Test configuration"""

    TESTING = True
    DEBUG = True
    API_AUTH = True
    SQLALCHEMY_DATABASE_URI = "%s_test" % os.environ.get("SQLALCHEMY_DATABASE_URI")
