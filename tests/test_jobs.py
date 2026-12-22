import threading
import time

import pytest

from app import jobs


def _wait(job_id, *statuses, timeout=5.0):
    limit = time.time() + timeout
    while time.time() < limit:
        job = jobs.api_job_status(job_id)
        if job["status"] in statuses:
            return job
        time.sleep(0.01)
    raise AssertionError(f"La tarea no llegó a {statuses}")


def test_las_tareas_pesadas_no_coinciden():
    running, peak, lock = [0], [0], threading.Lock()

    def heavy(progress_cb):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1

    ids = [jobs.start_job(heavy, label=f"T{i}", heavy=True) for i in range(4)]
    for job_id in ids:
        _wait(job_id, "done")
    assert peak[0] == 1


def test_cancelar_en_marcha_y_en_cola():
    release = threading.Event()

    def endless(progress_cb):
        while not release.is_set():
            try:
                progress_cb("Trabajando", 10)
            except Exception:  # como hacen los módulos de audio y video
                pass
            time.sleep(0.01)

    first = jobs.start_job(endless, label="Primera", heavy=True)
    second = jobs.start_job(lambda cb: "no debe correr", label="Segunda", heavy=True)
    time.sleep(0.05)
    assert jobs.api_job_status(second)["queued"] is True
    assert "Primera" in jobs.api_job_status(second)["progress"]["phase"]
    assert jobs.cancel_job(second)
    assert _wait(second, "cancelled")["result"] is None
    assert jobs.cancel_job(first)
    _wait(first, "cancelled")
    # La cola queda libre para la siguiente.
    third = jobs.start_job(lambda cb: 7, heavy=True)
    assert _wait(third, "done")["result"] == 7
    assert jobs.cancel_job(third) is False


def test_error_libera_la_clave_y_se_informa():
    def broken(progress_cb):
        raise RuntimeError("algo falló")

    first = jobs.start_job(broken, key="misma")
    assert _wait(first, "error")["error"] == "algo falló"
    assert jobs.start_job(lambda cb: 1, key="misma") != first


def test_listado_no_incluye_resultados():
    job_id = jobs.start_job(lambda cb: {"pesado": "x" * 1000}, kind="video", label="Tema")
    _wait(job_id, "done")
    listed = next(job for job in jobs.api_jobs()["jobs"] if job["id"] == job_id)
    assert listed["label"] == "Tema" and listed["kind"] == "video"
    assert "result" not in listed
