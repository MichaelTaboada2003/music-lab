"""
app.jobs
============
Gestor de tareas largas en background (descargas, sincronización, video…).
Cada job vive en un dict en memoria protegido por un Lock. Es suficiente
mientras la app corre en un solo proceso; si se escala a múltiples workers
habría que mover esto a Redis o similar.

Las tareas marcadas como `heavy` (Whisper, Demucs, render de video) pasan de
una en una por una cola: dos a la vez agotaban la memoria y tumbaban el
servidor.

Uso:
    from app.jobs import start_job, router as jobs_router

    def tarea(progress_cb):
        progress_cb("Preparando", 0)
        ...
        return {"resultado": ...}

    job_id = start_job(tarea, kind="video", label="Mi canción", heavy=True)
"""

import logging
import threading
import time
import uuid
from collections import deque

from fastapi import APIRouter, HTTPException

logger = logging.getLogger("music_lab.jobs")

_jobs: dict = {}
_jobs_lock = threading.Lock()
_active_keys: dict[str, str] = {}
JOB_RETENTION_SECONDS = 4 * 60 * 60
# Cuánto tiempo sigue apareciendo una tarea terminada en el panel de actividad.
RECENT_SECONDS = 10 * 60

_heavy_turn = threading.Condition(_jobs_lock)
_heavy_queue: deque[str] = deque()


class JobCancelled(BaseException):
    """La persona canceló la tarea.

    Hereda de BaseException a propósito: los módulos de audio y video envuelven
    `progress_cb` en `except Exception` y se tragarían la cancelación."""


def _cleanup_locked(now: float) -> None:
    """Evita que el historial de tareas crezca durante sesiones largas."""
    expired = [
        job_id
        for job_id, job in _jobs.items()
        if job["status"] != "running"
        and job.get("finished_at")
        and now - job["finished_at"] > JOB_RETENTION_SECONDS
    ]
    for job_id in expired:
        _jobs.pop(job_id, None)


def _wait_heavy_turn(job_id: str) -> None:
    """Bloquea hasta ser la primera tarea pesada de la cola."""
    with _heavy_turn:
        while _heavy_queue[0] != job_id:
            job = _jobs[job_id]
            if job["cancel"]:
                raise JobCancelled()
            ahead = _jobs.get(_heavy_queue[0], {})
            job["queued"] = True
            job["progress"] = {
                "phase": f"En cola, espera a que termine «{ahead.get('label') or 'otra tarea'}»",
                "pct": None,
            }
            _heavy_turn.wait(timeout=1.0)
        _jobs[job_id]["queued"] = False
        _jobs[job_id]["started_at"] = time.time()


def start_job(fn, key: str | None = None, *, kind: str = "", label: str = "",
              stem: str = "", heavy: bool = False) -> str:
    """Lanza `fn(progress_cb)` en un hilo. `progress_cb(phase: str, pct: float | None)`
    permite a la tarea reportar en qué fase está y (si se conoce) qué porcentaje
    lleva. Cuando pct es None, el frontend muestra una barra indeterminada.

    `kind`, `label` y `stem` describen la tarea en el panel de actividad;
    `heavy` la encola para que nunca corran dos pesadas a la vez.
    """
    now = time.time()
    with _jobs_lock:
        _cleanup_locked(now)
        if key and (active_id := _active_keys.get(key)):
            active = _jobs.get(active_id)
            if active and active["status"] == "running":
                return active_id
            _active_keys.pop(key, None)

        job_id = uuid.uuid4().hex
        _jobs[job_id] = {
            "id": job_id, "status": "running", "result": None, "error": None,
            "progress": {"phase": "En cola", "pct": None},
            "created_at": now, "started_at": now, "finished_at": None, "key": key,
            "kind": kind, "label": label, "stem": stem,
            "queued": False, "cancel": False,
        }
        if key:
            _active_keys[key] = job_id
        if heavy:
            _heavy_queue.append(job_id)

    def progress_cb(phase: str, pct=None):
        pct_val = None
        if pct is not None:
            try:
                pct_val = max(0, min(100, float(pct)))
            except (TypeError, ValueError):
                pct_val = None
        with _jobs_lock:
            j = _jobs.get(job_id)
            if j is None:
                return
            if j["cancel"]:
                raise JobCancelled()
            j["progress"] = {"phase": phase, "pct": pct_val}

    def finish(status: str, **fields):
        with _jobs_lock:
            job = _jobs[job_id]
            job.update(status=status, queued=False, finished_at=time.time(), **fields)

    def target():
        try:
            if heavy:
                _wait_heavy_turn(job_id)
            result = fn(progress_cb)
            finish("done", result=result, progress={"phase": "Listo", "pct": 100})
        except JobCancelled:
            finish("cancelled", error="Tarea cancelada.")
        except Exception as e:
            logger.exception("Falló la tarea %s (%s)", kind or key or job_id, label)
            finish("error", error=str(e).strip() or e.__class__.__name__)
        finally:
            with _heavy_turn:
                if heavy:
                    _heavy_queue.remove(job_id)
                    _heavy_turn.notify_all()
                if key and _active_keys.get(key) == job_id:
                    _active_keys.pop(key, None)

    threading.Thread(target=target, daemon=True, name=f"job-{kind or 'task'}").start()
    return job_id


def cancel_job(job_id: str) -> bool:
    """Pide parar una tarea. Se detiene en su siguiente aviso de progreso."""
    with _heavy_turn:
        job = _jobs.get(job_id)
        if not job or job["status"] != "running":
            return False
        job["cancel"] = True
        _heavy_turn.notify_all()
        return True


def _public(job: dict, now: float) -> dict:
    data = {name: value for name, value in job.items() if name not in ("key", "cancel")}
    data["cancelling"] = bool(job["cancel"] and job["status"] == "running")
    data["elapsed"] = round((job["finished_at"] or now) - job["started_at"], 1)
    return data


router = APIRouter(tags=["jobs"])


@router.get("/api/jobs")
def api_jobs():
    """Tareas en marcha y recién terminadas, para retomarlas tras recargar."""
    now = time.time()
    with _jobs_lock:
        _cleanup_locked(now)
        jobs = [
            _public(job, now) for job in _jobs.values()
            if job["status"] == "running" or now - (job["finished_at"] or 0) < RECENT_SECONDS
        ]
    for job in jobs:
        job.pop("result", None)  # una sincronización pesa cientos de KB
    return {"jobs": sorted(jobs, key=lambda job: job["created_at"])}


@router.get("/api/job/{job_id}")
def api_job_status(job_id: str):
    now = time.time()
    with _jobs_lock:
        _cleanup_locked(now)
        job = _jobs.get(job_id)
        if job:
            return _public(job, now)
    raise HTTPException(404, "Job no encontrado")


@router.post("/api/job/{job_id}/cancelar")
def api_job_cancel(job_id: str):
    if not cancel_job(job_id):
        raise HTTPException(409, "La tarea ya había terminado.")
    return {"status": "ok"}
