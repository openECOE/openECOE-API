from . import socketio, chrono_app
from enum import Enum
import json
import logging
import os


logger = logging.getLogger(__name__)

# Directorio del estado de los cronómetros (configuración de cada ECOE y estado de rondas y cronómetros), que se
# recupera al arrancar. Para no perderlo al reiniciar el contenedor, tiene que ser persistente (por ejemplo, un EFS).
CHRONO_DIR = os.path.join(os.environ.get('OPENECOE_CHRONO_DIR', '/tmp'), '')

# Límites de la configuración que acepta /load.
MAX_ROUNDS = 500
MAX_SCHEDULES = 500
MAX_EVENTS_PER_SCHEDULE = 20000
MAX_EVENTS_TOTAL = 100000
MAX_RERUNS = 1000
MAX_ID = 2 ** 31 - 1
MIN_SCHEDULE_DURATION = 1  # segundos
MAX_SCHEDULE_DURATION = 4 * 60 * 60  # segundos (4 h)
MAX_TEXT_LENGTH = 5000
MAX_STATIONS_PER_EVENT = 5000


class Status(Enum):
    CREATED = 1
    RUNNING = 2
    PAUSED = 3
    FINISHED = 4
    ABORTED = 5

    def __format__(self, spec):
        return f'{self.name}'

def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_id(value):
    return _is_int(value) and 1 <= value <= MAX_ID


def _is_text_or_none(value):
    return value is None or (isinstance(value, str) and len(value) <= MAX_TEXT_LENGTH)


def validate_config(config):
    """Valida el esquema de la configuración de /load. Devuelve un mensaje de error o None si es válida."""
    if not isinstance(config, dict):
        return 'La configuración debe ser un objeto'

    ecoe = config.get('ecoe')
    if not isinstance(ecoe, dict):
        return 'Falta ecoe'
    if not _is_id(ecoe.get('id')):
        return 'ecoe.id debe ser un entero entre 1 y %d' % MAX_ID
    if not _is_text_or_none(ecoe.get('name')):
        return 'ecoe.name debe ser una cadena o nulo'
    if not _is_text_or_none(ecoe.get('organization_name')):
        return 'ecoe.organization_name no es válido'
    for key in ('organization', 'time_start'):
        if key not in ecoe:
            return 'Falta ecoe.%s' % key
    organization = ecoe['organization']
    if not (organization is None or _is_int(organization) or _is_text_or_none(organization)):
        return 'ecoe.organization no es válido'
    if not _is_text_or_none(ecoe['time_start']):
        return 'ecoe.time_start no es válido'

    tfc = config.get('tfc')
    if not isinstance(tfc, str) or not tfc:
        return 'tfc debe ser una cadena no vacía'

    rounds = config.get('rounds')
    if not isinstance(rounds, list) or len(rounds) > MAX_ROUNDS:
        return 'rounds debe ser una lista de hasta %d rondas' % MAX_ROUNDS
    round_ids = set()
    for r in rounds:
        if not isinstance(r, dict) or not _is_id(r.get('id')):
            return 'rounds[].id debe ser un entero entre 1 y %d' % MAX_ID
        if not _is_text_or_none(r.get('name')):
            return 'rounds[].name no es válido'
        if r['id'] in round_ids:
            return 'rounds[].id repetido'
        round_ids.add(r['id'])

    schedules = config.get('schedules')
    if not isinstance(schedules, list) or len(schedules) > MAX_SCHEDULES:
        return 'schedules debe ser una lista de hasta %d fases' % MAX_SCHEDULES
    total_events = 0
    for sch in schedules:
        if not isinstance(sch, dict):
            return 'schedules[] debe ser un objeto'
        duration = sch.get('duration')
        if not _is_int(duration) or not MIN_SCHEDULE_DURATION <= duration <= MAX_SCHEDULE_DURATION:
            return 'schedules[].duration fuera de rango'
        if not _is_text_or_none(sch.get('name')):
            return 'schedules[].name no es válido'
        events = sch.get('events')
        if not isinstance(events, list) or len(events) > MAX_EVENTS_PER_SCHEDULE:
            return 'schedules[].events debe ser una lista de hasta %d eventos' % MAX_EVENTS_PER_SCHEDULE
        total_events += len(events)
        if total_events > MAX_EVENTS_TOTAL:
            return 'Demasiados eventos (máximo %d)' % MAX_EVENTS_TOTAL
        for ev in events:
            if not isinstance(ev, dict):
                return 'schedules[].events[] debe ser un objeto'
            if not _is_int(ev.get('t')) or ev['t'] < 0:
                return 'schedules[].events[].t no es válido'
            if not _is_text_or_none(ev.get('message')) or not _is_text_or_none(ev.get('sound')):
                return 'schedules[].events[] message o sound no son válidos'
            stations = ev.get('stations')
            if (not isinstance(stations, list) or len(stations) > MAX_STATIONS_PER_EVENT
                    or not all(_is_int(x) and x >= 0 for x in stations)):
                return 'schedules[].events[].stations no es válido'

    reruns = config.get('reruns')
    if not _is_int(reruns) or not 0 <= reruns <= MAX_RERUNS:
        return 'reruns fuera de rango'

    return None


class Manager:
    path = CHRONO_DIR
    file_template = path + 'config_ecoe_%d.json'

    @staticmethod
    def config_filename(ecoe_id):
        return Manager.file_template % ecoe_id

    @staticmethod
    def has_config_file(ecoe_id):
        return os.path.exists(Manager.config_filename(ecoe_id))

    @staticmethod
    def is_valid_config(config):
        if not isinstance(config, dict):
            return False

        required_keys = {'ecoe', 'rounds', 'schedules', 'reruns', 'tfc'}
        if not required_keys.issubset(config.keys()):
            return False

        return isinstance(config.get('ecoe'), dict) and 'id' in config.get('ecoe', {})

    @staticmethod
    def create_config(config):
        ecoe = ECOE(config)

        chrono_app.ecoes.append(ecoe)
        filename = Manager.file_template % ecoe.id

        with open(filename, 'w') as f:
            json.dump(config, f)

        return ecoe

    @staticmethod
    def delete_config(ecoe_id):
        try:
            chrono_app.ecoes.remove(Manager.find_ecoe(ecoe_id))
        except ValueError:
            pass
        filename = Manager.config_filename(ecoe_id)
        Manager.delete_file(filename)

    @staticmethod
    def cleanup_orphan_runtime(ecoe_id):
        ecoe = Manager.find_ecoe(ecoe_id)
        if ecoe is None:
            return False

        for e_round in ecoe.rounds:
            try:
                e_round.abort()
                e_round.chrono.stop()
                Manager.delete_file(e_round.status_filename)
            except Exception as exc:
                logger.warning(
                    'Error cleaning orphan chrono runtime for ecoe %s, round %s: %s',
                    ecoe_id,
                    e_round.id,
                    exc,
                )

        Manager.delete_config(ecoe_id)
        return True

    @staticmethod
    def load_status_from_file(filename):
        status = {}

        try:
            with open(filename, 'r') as json_file:
                status = json.load(json_file)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

        return status

    @staticmethod
    def delete_file(filename):

        try:
            os.remove(filename)
        except OSError:
            pass

    @staticmethod
    def reload_status():

        ecoe_configs = Manager.get_ecoe_config_files()

        for ecoe_config in ecoe_configs:
            if not Manager.is_valid_config(ecoe_config):
                logger.warning('Skipping invalid chrono config while reloading status')
                continue

            # 1. Create configuration in app memory
            ecoe = Manager.create_config(ecoe_config)

            # 2. Load objects
            for e_round in ecoe.rounds:
                try:
                    round_status = Manager.load_status_from_file(e_round.status_filename)

                    if len(round_status) > 0:

                        chrono_status = Manager.load_status_from_file(e_round.chrono.status_filename)

                        if len(chrono_status) > 0:
                            e_round.chrono.minutes = chrono_status['minutes']
                            e_round.chrono.seconds = chrono_status['seconds']
                            # En el fichero el estado está por su nombre: sin convertirlo a Status, un cronómetro
                            # pausado no se reconocería como tal y seguiría corriendo.
                            e_round.chrono.state = Status[chrono_status['state']]

                        ecoe.threads.append(socketio.start_background_task(target=e_round.start,
                                                                               state=Status[round_status['state']],
                                                                               current_rerun=round_status['current_rerun'],
                                                                               idx_schedule=round_status['current_idx_schedule']))
                except (KeyError, TypeError, ValueError) as exc:
                    logger.warning(
                        'Skipping round reload for ecoe %s, round %s due to invalid status payload: %s',
                        ecoe.id,
                        e_round.id,
                        exc,
                    )

    @staticmethod
    def get_list_files(path):
        return os.listdir(path)

    @staticmethod
    def get_ecoe_config_files(ecoe_id=None):
        path = Manager.path
        files = Manager.get_list_files(path)
        configs = []
        if ecoe_id is not None:
            configs.append(Manager.load_status_from_file(Manager.config_filename(ecoe_id)))
        else:
            for file in files:
                if file.endswith('.json'):
                    conf = Manager.load_status_from_file(path + file)
                    configs.append(conf)

        return configs


    @staticmethod
    def find_round_conflict(ecoe_id, round_ids):
        """Id de ronda que ya pertenece a otra ECOE cargada, o None."""
        round_ids = set(round_ids)
        for other in chrono_app.ecoes:
            if other.id == ecoe_id:
                continue
            for e_round in other.rounds:
                if e_round.id in round_ids:
                    return e_round.id
        return None

    @staticmethod
    def find_ecoe(ecoe_id):
        return next((x for x in chrono_app.ecoes if x.id == ecoe_id), None)

class ECOE:
    def __init__(self, config):
        ecoe_config = config['ecoe']

        # La configuración anterior la borra la ruta /load, una vez validada la nueva.
        self.id = ecoe_config['id']
        self.name = ecoe_config['name']
        self.organization = ecoe_config['organization']
        self.time_start = ecoe_config['time_start']
        self.tfc = config['tfc']
        self.rounds = []
        self.threads = []
        for r in config['rounds']:
            self.rounds.append(Round(r['id'], config['schedules'], config['reruns']))

class Round:
    def __init__(self, id, schedules, num_reruns):
        self.id = id
        self.namespace = '/round%d' % id
        self.chrono = Chrono(id, self.namespace)
        self.schedules = schedules
        self.num_reruns = num_reruns
        self.state = Status.CREATED

    def abort(self):
        self.state = Status.ABORTED

    def is_aborted(self):
        return self.state == Status.ABORTED

    def dump(self, current_rerun, current_idx_schedule):

        status = {
            'state': f"{self.state}",
            'current_rerun': current_rerun,
            'current_idx_schedule': current_idx_schedule
        }

        with open(self.status_filename, 'w') as f:
            json.dump(status, f)

    @property
    def status_filename(self):
        return Manager.path + 'round.%d.status' % self.id

    def start(self, state=Status.RUNNING, current_rerun=1, idx_schedule=0):

        self.state = state

        for n_rerun in range(current_rerun, self.num_reruns + 1):

            for schedule in self.schedules[idx_schedule:]:

                if self.is_aborted():
                    break

                socketio.emit('init_stage', {'num_rerun': n_rerun, 'total_reruns': self.num_reruns}, namespace=self.namespace)
                self.dump(n_rerun, idx_schedule)

                self.chrono.play(schedule, current_rerun=n_rerun, total_reruns=self.num_reruns)

                socketio.sleep(1)
                self.chrono.reset()

                idx_schedule += 1

            # reset index for next iteration
            idx_schedule = 0

            if self.is_aborted():
                socketio.emit('aborted', {'id': self.id}, namespace=self.namespace)
                break

        if not self.is_aborted():
            socketio.emit('end_round', {'data': 'Fin rueda %s' % self.id, 'id': self.id}, namespace=self.namespace)
            if self.chrono.loop:
                self.start()

        Manager.delete_file(self.status_filename)


class Chrono:
    def __init__(self, id, namespace, minutes=0, seconds=0):
        self.id = id
        self.namespace = namespace
        self.minutes = minutes
        self.seconds = seconds
        self.state = Status.CREATED
        self.loop = False

    def reset(self):

        self.state = Status.CREATED
        self.minutes = 0
        self.seconds = 0

    def dump(self):

        status = {
            'minutes': self.minutes,
            'seconds': self.seconds,
            'state': f"{self.state}"
        }

        with open(self.status_filename, 'w') as f:
            json.dump(status, f)

    @property
    def status_filename(self):
        return Manager.path + 'chrono.%d.status' % self.id

    def _create_tic_tac_dict(self, t, current_rerun, total_reruns, schedule):

        return {
            't': t,
            'minutes': '{:02d}'.format(self.minutes),
            'seconds': '{:02d}'.format(self.seconds),
            'stopped': 'S' if self.is_paused() else 'N',
            'num_rerun': current_rerun,
            'total_reruns': total_reruns,
            'stage': schedule,
            'id': self.id,
            'state': f"{self.state}",
            'loop': self.loop
        }

    def play(self, schedule, current_rerun, total_reruns):

        duration = schedule['duration']
        events = schedule['events']
        stage_name = schedule['name']

        if self.state == Status.CREATED:
            self.activate()

        start_second = self.minutes * 60 + self.seconds

        for t in range(start_second, duration + 1):

            if self.state ==Status.FINISHED:
                break

            if t % 60 == 0 and self.seconds == 59:
                self.minutes += 1
                self.seconds = 0
            else:
                self.seconds = t % 60

            tic_tac = self._create_tic_tac_dict(t, current_rerun, total_reruns, schedule)

            socketio.emit('tic_tac', tic_tac, namespace=self.namespace)
            self.dump()

            while self.is_paused():
                tic_tac = self._create_tic_tac_dict(t, current_rerun, total_reruns, schedule)
                socketio.emit('tic_tac', tic_tac, namespace=self.namespace)
                socketio.sleep(0.5)

            # send events
            for e in events:
                if e['t'] == t:
                    # TODO: Change print values to UTF8 or use logger library
                    #print (time.strftime("%H:%M:%S") + " [%s] Rueda %d enviando evento en t = %d para %s" % (stage_name, self.id, t, ','.join(map(str, e['stations']))))
                    socketio.emit('evento',
                                  {
                                      'data': e['message'],
                                      'sound': e['sound'],
                                      'stage': schedule,
                                      'target': ','.join(map(str, e['stations']))
                                  },
                                  namespace=self.namespace)

            if t == duration:
                self.stop()
                break

            socketio.sleep(1)

    def activate(self):
        self.state = Status.RUNNING

    def stop(self):
        self.state = Status.FINISHED
        Manager.delete_file(self.status_filename)

    def pause(self):
        self.state = Status.PAUSED

    def is_paused(self):
        return self.state == Status.PAUSED
