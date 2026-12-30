"""Runs the agent in the background, so it keeps going while you look at other pages.

Streamlit re-runs the page on every click, which would stop any work done inside it.
So the page only adds emails to a queue here. A separate thread does the work,
and the page looks at `jobs` once a second to draw progress.
"""
import threading
from dataclasses import dataclass, field

import httpx

import agent
import db
from inbox import Email


@dataclass
class Job:
    mail: Email
    state: str = "waiting"                       # waiting, running, done or failed
    stages: list = field(default_factory=list)
    run_ids: list = field(default_factory=list)
    error: str = ""


jobs: list[Job] = []                             # the current batch
failed_ids: set = set()                          # so automatic mode doesn't retry the same email forever
_lock = threading.Lock()


def busy():
    return any(j.state in ("waiting", "running") for j in jobs)


def add(mails):
    """Queue emails. Starts a fresh batch if the last one has finished."""
    with _lock:
        was_busy = busy()
        if not was_busy:
            jobs.clear()
        known = {j.mail.id for j in jobs} | set(db.runs()["email_id"])
        new = [m for m in mails if m.id not in known]
        failed_ids.difference_update(m.id for m in new)
        jobs.extend(Job(m) for m in new)
        if new and not was_busy:
            threading.Thread(target=_work, daemon=True).start()


def clear():
    with _lock:
        if not busy():
            jobs.clear()
            failed_ids.clear()


def _next():
    with _lock:
        for job in jobs:
            if job.state == "waiting":
                job.state = "running"
                return job
    return None


def _work():
    while job := _next():
        try:
            for stage in agent.process(job.mail):
                if job.stages and not job.stages[-1].done:
                    job.stages[-1] = stage       # the finished version replaces the "running" one
                else:
                    job.stages.append(stage)
                if stage.run_id:
                    job.run_ids.append(stage.run_id)
            job.state = "done"
        except Exception as e:
            code = getattr(e, "code", None) or 0
            overloaded = code == 429 or code >= 500 or isinstance(e, httpx.TransportError)
            with _lock:
                job.error = ("Gemini is busy or over its limit right now." if overloaded
                             else f"This email couldn't be processed: {e}")
                failed_ids.add(job.mail.id)
                for other in jobs:               # the rest would fail too, so put them back in the inbox
                    if other.state == "waiting":
                        failed_ids.add(other.mail.id)
                jobs[:] = [j for j in jobs if j.state != "waiting"]
                job.state = "failed"
