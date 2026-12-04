import threading

from chrono import chrono_app
from chrono.classes import Manager, Status


def _signed(method, path, body=b"", tfc="tok"):
    from configs.chrono_signature import CHRONO_KEY_HEADER, sign_request

    return {"tfc": tfc, CHRONO_KEY_HEADER: sign_request(chrono_app.config["SECRET_KEY"], method, path, body)}


class DummyChrono:
    def __init__(self, state):
        self.state = state


class DummyRound:
    def __init__(self, round_id, state):
        self.id = round_id
        self.chrono = DummyChrono(state)
        self.status_filename = f"/nonexistent/round.{round_id}.status"


class DummyEcoe:
    def __init__(self, ecoe_id, rounds, threads=()):
        self.id = ecoe_id
        self.tfc = "tok"
        self.rounds = rounds
        self.threads = list(threads)


def _setup(tmp_path, monkeypatch, ecoe):
    monkeypatch.setattr(Manager, "path", f"{tmp_path}/")
    monkeypatch.setattr(Manager, "file_template", f"{tmp_path}/config_ecoe_%d.json")
    (tmp_path / f"config_ecoe_{ecoe.id}.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(chrono_app, "ecoes", [ecoe], raising=False)
    return chrono_app.test_client()


def _finishing_thread(delay):
    ev = threading.Event()
    t = threading.Thread(target=lambda: ev.wait(delay))
    t.start()
    return t


def test_delete_waits_for_finishing_threads_after_abort(tmp_path, monkeypatch):
    ecoe = DummyEcoe(1, [DummyRound(1, Status.FINISHED)], [_finishing_thread(0.3)])
    client = _setup(tmp_path, monkeypatch, ecoe)

    r = client.delete("/1", headers=_signed("DELETE", "/1"))

    assert r.status_code == 200
    assert Manager.find_ecoe(1) is None
    assert client.get("/configurations").get_json(force=True) == []


def test_delete_conflict_with_running_round(tmp_path, monkeypatch):
    ecoe = DummyEcoe(2, [DummyRound(1, Status.RUNNING)])
    client = _setup(tmp_path, monkeypatch, ecoe)

    assert client.delete("/2", headers=_signed("DELETE", "/2")).status_code == 409
    assert Manager.find_ecoe(2) is ecoe


def test_delete_conflict_with_paused_round(tmp_path, monkeypatch):
    ecoe = DummyEcoe(3, [DummyRound(1, Status.PAUSED)])
    client = _setup(tmp_path, monkeypatch, ecoe)

    assert client.delete("/3", headers=_signed("DELETE", "/3")).status_code == 409


def test_delete_conflict_if_threads_do_not_finish(tmp_path, monkeypatch):
    import chrono.routes as routes
    monkeypatch.setattr(routes, "DELETE_JOIN_TIMEOUT", 0.2)
    t = _finishing_thread(1.5)
    ecoe = DummyEcoe(4, [DummyRound(1, Status.FINISHED)], [t])
    client = _setup(tmp_path, monkeypatch, ecoe)

    try:
        assert client.delete("/4", headers=_signed("DELETE", "/4")).status_code == 409
    finally:
        t.join()
