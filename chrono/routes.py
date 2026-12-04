from . import socketio, chrono_app
from .classes import Manager, Status, validate_config
from configs.chrono_signature import CHRONO_KEY_HEADER, sign_request
import hmac
import json
import time

from flask import request
from functools import wraps


def _safe_equals(a, b):
    """Comparación en tiempo constante de dos cadenas (False si alguna no es texto o está vacía)."""
    if not isinstance(a, str) or not isinstance(b, str) or not a or not b:
        return False
    return hmac.compare_digest(a.encode('utf-8'), b.encode('utf-8'))


def requires_signature(f):
    """Exige la cabecera X-Chrono-Key: HMAC-SHA256(SECRET_KEY, método + ruta + cuerpo). Si falla, 401 sin tocar nada."""
    @wraps(f)
    def decorated(*args, **kwargs):
        secret = chrono_app.config.get('SECRET_KEY')
        if not secret:
            chrono_app.logger.warning('SECRET_KEY vacío: se rechazan las llamadas de control al cronómetro')
            return 'Not authorized', 401
        expected = sign_request(secret, request.method, request.path, request.get_data())
        if not _safe_equals(request.headers.get(CHRONO_KEY_HEADER), expected):
            return 'Not authorized', 401
        return f(*args, **kwargs)

    return decorated


def requires_tfc(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        tfc_header = request.headers.get('tfc')
        ecoe_id = ''
        if 'ecoe_id' in kwargs:
            ecoe_id = kwargs['ecoe_id']
        # # Only start if "tfc" is the same in the file and the param send
        if not check_tfc(tfc_header, ecoe_id):
            return 'Not authorized', 401
        else:
            return f(*args, **kwargs)

    return decorated


@chrono_app.route('/abort/<int:ecoe_id>', methods=['POST'])
@requires_signature
@requires_tfc
def abort_all(ecoe_id):
    ecoe = Manager.find_ecoe(ecoe_id)
    if ecoe is not None:
        for e_round in ecoe.rounds:
            e_round.abort()
            e_round.chrono.stop()
        return '', 200
    else:
        return 'ECOE %d not found'%ecoe_id, 404


def manage_chronos(active, ecoe_id, round_id):
    ecoe = Manager.find_ecoe(ecoe_id)

    if round_id is None:
        for e_round in ecoe.rounds:
            if active:
                e_round.chrono.activate()
            else:
                e_round.chrono.pause()
    else:
        e_rounds = [c for c in ecoe.rounds if c.id == round_id]

        if active:
            e_rounds[0].chrono.activate()
        else:
            e_rounds[0].chrono.pause()


@chrono_app.route('/pause/<int:ecoe_id>', methods=['POST'])
@chrono_app.route('/pause/<int:ecoe_id>/<int:round_id>', methods=['POST'])
@requires_signature
@requires_tfc
def pause_chronos(ecoe_id, round_id=None):
    manage_chronos(active=False, ecoe_id=ecoe_id, round_id=round_id)
    return '', 200


@chrono_app.route('/play/<int:ecoe_id>', methods=['POST'])
@chrono_app.route('/play/<int:ecoe_id>/<int:round_id>', methods=['POST'])
@requires_signature
@requires_tfc
def play_chronos(ecoe_id, round_id=None):
    manage_chronos(active=True, ecoe_id=ecoe_id, round_id=round_id)
    return '', 200


def has_threads_alive(ecoe_id):
    ecoe = Manager.find_ecoe(ecoe_id)
    if ecoe is None:
        return False
    else:
        ecoe.threads = [t for t in ecoe.threads if t.is_alive()]
        return len(ecoe.threads) > 0


def reconcile_orphan_runtime(ecoe_id):
    ecoe = Manager.find_ecoe(ecoe_id)
    if ecoe is None:
        return

    if Manager.has_config_file(ecoe_id):
        return

    chrono_app.logger.warning(
        'Detected orphan chrono runtime for ecoe %s (missing config file). Cleaning up runtime state.',
        ecoe_id,
    )
    Manager.cleanup_orphan_runtime(ecoe_id)


@chrono_app.route('/load', methods=['POST'])
@requires_signature
def load_configuration():
    config = request.get_json(silent=True)

    # Primero se valida todo: hasta entonces no se borra ni se cambia nada.
    error = validate_config(config)
    if error is not None:
        return 'Config error: %s' % error, 400

    ecoe_id = config['ecoe']['id']

    if Manager.find_round_conflict(ecoe_id, [r['id'] for r in config['rounds']]) is not None:
        return 'Alguna ronda ya pertenece a otra ECOE cargada', 409

    reconcile_orphan_runtime(ecoe_id)

    if has_threads_alive(ecoe_id):
        return 'No cargado porque los cronos ya están iniciados', 409

    Manager.delete_config(ecoe_id)
    Manager.create_config(config)

    return 'OK', 200


DELETE_JOIN_TIMEOUT = 3  # segundos, en total, esperando a los hilos que están terminando


def has_active_rounds(ecoe):
    """Alguna ronda en marcha o en pausa (mismo estado que expone /rounds-status)."""
    return any(r.chrono.state in (Status.RUNNING, Status.PAUSED) for r in ecoe.rounds)


def wait_threads_finish(ecoe, timeout=None):
    """Espera (hasta `timeout` s en total) a que acaben los hilos de la ECOE. True si ya no queda ninguno vivo."""
    if timeout is None:
        timeout = DELETE_JOIN_TIMEOUT  # se lee aquí para poder cambiarlo en tiempo de ejecución
    deadline = time.monotonic() + timeout
    for t in list(ecoe.threads):
        remaining = deadline - time.monotonic()
        if remaining > 0:
            t.join(remaining)  # interfaz de threading.Thread (async_mode="threading")
    ecoe.threads = [t for t in ecoe.threads if t.is_alive()]
    return len(ecoe.threads) == 0


@chrono_app.route('/<int:ecoe_id>', methods=['DELETE'])
@requires_signature
@requires_tfc
def delete_configuration(ecoe_id):
    reconcile_orphan_runtime(ecoe_id)

    ecoe = Manager.find_ecoe(ecoe_id)
    if ecoe is not None:
        # Se recomprueba tras la espera: una ronda pudo arrancar mientras tanto.
        if has_active_rounds(ecoe) or not wait_threads_finish(ecoe) or has_active_rounds(ecoe):
            return 'No eliminado porque los cronos ya están iniciados', 409

    Manager.delete_config(ecoe_id)

    return 'OK', 200


@chrono_app.route('/start/<int:ecoe_id>', methods=['POST'])
@requires_signature
@requires_tfc
def start_chronos(ecoe_id):
    reconcile_orphan_runtime(ecoe_id)

    if not has_threads_alive(ecoe_id):

        ecoe = Manager.find_ecoe(ecoe_id)

        if ecoe is not None:
            for e_round in ecoe.rounds:
                ecoe.threads.append(socketio.start_background_task(target=e_round.start))

            return 'OK', 200
        else:
            return 'ECOE %d not found' % ecoe_id, 404
    else:
        return 'Cronos ya iniciados', 409


def check_tfc(tfc, ecoe_id):
    ecoe = Manager.find_ecoe(ecoe_id)

    if ecoe is None:
        return False
    return _safe_equals(tfc, ecoe.tfc)


@chrono_app.route('/configurations')
@chrono_app.route('/configurations/<int:ecoe_id>')
def get_configurations(ecoe_id=None):
    configs = Manager.get_ecoe_config_files(ecoe_id)

    for conf in configs:
        # If tfc exists, remove from configurations info
        if 'tfc' in conf:
            del conf['tfc']

    return json.dumps(configs), 200

@chrono_app.route('/loop/<int:ecoe_id>', methods=['POST'])
@requires_signature
@requires_tfc
def play_chrono_on_loop(ecoe_id=None):
    ecoe = Manager.find_ecoe(ecoe_id)
    if ecoe is None:
        return 'ECOE %d not found' % ecoe_id, 404
    
    body = request.get_json()
    if 'loop' not in body:
        return 'Request body error', 500
    
    loop = body['loop']

    for e_round in ecoe.rounds:
        e_round.chrono.loop = loop
    
    return 'OK', 200

@chrono_app.route('/rounds-status/<int:ecoe_id>')
def get_status(ecoe_id=None):
    ecoe = Manager.find_ecoe(ecoe_id)
    if ecoe is None:
        return 'ECOE %d not found' % ecoe_id, 404

    status = {}
    for e_round in ecoe.rounds:
        status[str(e_round.id)] = f"{e_round.chrono.state}"

    return json.dumps(status), 200

###############################

@socketio.on('connect')
def test_connect():
    print('Client connected')


@socketio.on('disconnect')
def test_disconnect():
    print('Client disconnected')

################################
