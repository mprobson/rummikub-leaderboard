"""FastAPI web app: student login/submit/leaderboard/game replay + admin.

Run from the repo root:  uv run uvicorn web.app:app --host 0.0.0.0 --port 8000
Auth: students log in with name + instructor-issued token (session cookie,
HMAC-signed). Admin routes need the admin token (cookie after /admin/login, or
the x-admin-token header for API calls).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from rummikub import gitstore
from rummikub.config import load_config
from rummikub.db import DB
from rummikub.submissions import store_submission
from rummikub.tournament import Tournament

WEB_DIR = Path(__file__).resolve().parent
SESSION_TTL = 7 * 86400

log = logging.getLogger("web.app")


def create_app(cfg: dict) -> FastAPI:
    app = FastAPI(title="Rummikub Leaderboard")
    app.state.cfg = cfg
    app.state.db = DB(cfg["paths"]["database"])
    # submission git history is best-effort: fail loudly at startup if the
    # environment can't support it (no git binary, unwritable repos dir)
    if shutil.which("git") is None:
        log.warning("git binary not on PATH — submission git history is DISABLED")
    else:
        try:
            os.makedirs(gitstore.repos_dir(cfg), exist_ok=True)
        except OSError as exc:
            log.warning("cannot create repos dir %r (%s) — submission git history "
                        "will fail on every upload", gitstore.repos_dir(cfg), exc)
    app.state.jobs: dict[str, dict] = {}
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=WEB_DIR / "templates")
    templates.env.filters["humantime"] = (
        lambda ts: datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S"))

    db: DB = app.state.db
    secret = str(cfg["web"].get("admin_token", "change-me")).encode()

    # --- sessions ---------------------------------------------------------
    def _sig(msg: str) -> str:
        return hmac.new(secret, msg.encode(), hashlib.sha256).hexdigest()

    def _session_cookie(payload: str) -> str:
        exp = int(time.time()) + SESSION_TTL
        msg = f"{payload}:{exp}"
        return f"{msg}:{_sig(msg)}"

    def _session_valid(cookie: str | None, payload: str) -> bool:
        if not cookie:
            return False
        try:
            got_payload, exp, sig = cookie.rsplit(":", 2)
        except ValueError:
            return False
        if got_payload != payload or int(exp) < time.time():
            return False
        return hmac.compare_digest(sig, _sig(f"{payload}:{exp}"))

    def current_student(request: Request):
        cookie = request.cookies.get("session")
        if not cookie:
            return None
        try:
            sid, exp, sig = cookie.rsplit(":", 2)
            msg = f"{sid}:{exp}"
            if int(exp) < time.time() or not hmac.compare_digest(sig, _sig(msg)):
                return None
            return db.conn.execute("SELECT * FROM students WHERE id=?", (int(sid),)).fetchone()
        except (ValueError, TypeError):
            return None

    def require_student(request: Request):
        student = current_student(request)
        if not student:
            raise HTTPException(status_code=303, headers={"Location": "/login"})
        return student

    def require_admin(request: Request):
        if request.headers.get("x-admin-token") == cfg["web"].get("admin_token"):
            return
        if _session_valid(request.cookies.get("admin_session"), "admin"):
            return
        raise HTTPException(status_code=303, headers={"Location": "/admin/login"})

    def page(request: Request, name: str, **ctx):
        ctx.setdefault("student", current_student(request))
        return templates.TemplateResponse(request, name, ctx)

    # --- student pages ------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    async def leaderboard(request: Request):
        standings = db.standings()
        games = db.games()[:25]
        return page(request, "leaderboard.html", standings=standings, games=games)

    @app.get("/api/leaderboard")
    async def api_leaderboard():
        return JSONResponse({"standings": [dict(r) for r in db.standings()]})

    @app.get("/login", response_class=HTMLResponse)
    async def login_form(request: Request, error: str = ""):
        return page(request, "login.html", error=error)

    @app.post("/login")
    async def login(request: Request, name: str = Form(""), token: str = Form("")):
        student = db.authenticate(name, token)
        if not student:
            return page(request, "login.html", error="Unknown name or bad token.")
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie("session", _session_cookie(str(student["id"])), httponly=True)
        return resp

    @app.get("/logout")
    async def logout():
        resp = RedirectResponse("/", status_code=303)
        resp.delete_cookie("session")
        return resp

    @app.get("/submit", response_class=HTMLResponse)
    async def submit_form(request: Request, error: str = "", ok: str = ""):
        require_student(request)
        return page(request, "submit.html", error=error, ok=ok)

    @app.post("/submit")
    async def submit(request: Request,
                     file: UploadFile | None = File(None),
                     code: str = Form(""), filename: str = Form(""), note: str = Form("")):
        student = require_student(request)
        if file is not None and file.filename:
            fname, data = file.filename, await file.read()
        elif code.strip():
            fname = filename or "player.py"
            data = code.encode()
        else:
            return page(request, "submit.html", error="Upload a .zip or .py file, or paste code.")
        try:
            sub_id = store_submission(cfg, db, student["id"], fname, data,
                                      source="web", note=note)
        except ValueError as exc:
            return page(request, "submit.html", error=str(exc))
        return page(request, "submit.html", ok=f"Submission #{sub_id} ({fname}) is now active.")

    def _history_rows(student_id: int):
        return db.list_submissions(student_id)

    def _diff_page(request: Request, name: str, from_id: int, to_id: int, back: str):
        row_from = db.submission_by_id(from_id)
        row_to = db.submission_by_id(to_id)
        if not row_from or not row_to:
            raise HTTPException(404, "no such submission")
        if not row_from["git_commit"] or not row_to["git_commit"]:
            return page(request, "diff.html", error="git history unavailable for these submissions",
                        back=back, student_name=name)
        d = gitstore.diff(cfg, name, row_from["git_commit"], row_to["git_commit"])
        if d is None:
            return page(request, "diff.html", error="could not compute diff",
                        back=back, student_name=name)
        return page(request, "diff.html", student_name=name, back=back,
                    from_id=from_id, to_id=to_id, stat=d["stat"],
                    patch=d["patch"], truncated=d["truncated"])

    @app.get("/submissions", response_class=HTMLResponse)
    async def my_submissions(request: Request, error: str = ""):
        student = require_student(request)
        rows = _history_rows(student["id"])
        return page(request, "submissions.html", rows=rows, error=error,
                    student_name=student["name"], back=None)

    @app.get("/submissions/diff", response_class=HTMLResponse)
    async def my_diff(request: Request, from_: int = Query(0, alias="from"), to: int = 0):
        student = require_student(request)
        for sid in (from_, to):
            row = db.submission_by_id(sid)
            if row and row["student_id"] != student["id"]:
                raise HTTPException(403, "not your submission")
        return _diff_page(request, student["name"], from_, to, back="/submissions")

    @app.get("/admin/history/{name}", response_class=HTMLResponse)
    async def admin_history(request: Request, name: str):
        require_admin(request)
        with db._lock:
            student = db.conn.execute("SELECT * FROM students WHERE name=?", (name,)).fetchone()
        if not student:
            raise HTTPException(404, "no such student")
        return page(request, "submissions.html", rows=_history_rows(student["id"]),
                    student_name=name, back=f"/admin/history/{name}", admin=True, student=student)

    @app.get("/admin/diff/{name}", response_class=HTMLResponse)
    async def admin_diff(request: Request, name: str, from_: int = Query(0, alias="from"), to: int = 0):
        require_admin(request)
        return _diff_page(request, name, from_, to, back=f"/admin/history/{name}")

    @app.post("/practice")
    async def practice(request: Request):
        """Run one practice game (active submission + bots) in the background.
        Practice games are recorded but excluded from the leaderboard. One
        unfinished practice game per student at a time."""
        student = require_student(request)
        sub = db.active_submission(student["id"])
        if not sub:
            return RedirectResponse("/submit", status_code=303)
        for g in db.unfinished_practice_games():
            if student["name"] in g["players"].split(","):
                with db._lock:
                    rows = db.conn.execute(
                        "SELECT id, filename, created_at, is_active FROM submissions"
                        " WHERE student_id=? ORDER BY id DESC", (student["id"],)
                    ).fetchall()
                return page(request, "submissions.html", rows=rows,
                            error="You already have a practice game running — watch it under Games.")
        subs_dir = Path(cfg["paths"]["submissions_dir"])
        src = str(subs_dir / str(student["id"]) / str(sub["id"]))
        job_id = secrets.token_hex(8)
        app.state.jobs[job_id] = {"id": job_id, "status": "running", "round": "practice",
                                  "players": [student["name"]]}

        def work():
            try:
                res = Tournament(cfg, db).run_practice_game(student["name"], src)
                app.state.jobs[job_id] = {"id": job_id, "status": "done", "round": "practice",
                                          "players": [student["name"]],
                                          "winners": {res.game_id: res.winner}}
            except Exception as exc:  # noqa: BLE001 - surfaced in the admin UI
                app.state.jobs[job_id] = {"id": job_id, "status": "error", "round": "practice",
                                          "players": [student["name"]], "error": repr(exc)}

        threading.Thread(target=work, daemon=True).start()
        return RedirectResponse("/games", status_code=303)

    @app.get("/games", response_class=HTMLResponse)
    async def games_list(request: Request, tournament: int = 0):
        tid = tournament or None
        return page(request, "games.html", games=db.games(tournament_id=tid),
                    tournament=tid)

    # --- one-off tournaments (public results; games count on the leaderboard) -
    @app.get("/tournaments", response_class=HTMLResponse)
    async def tournaments_list(request: Request):
        events = [(e, db.tournament_standings(e["id"])) for e in db.list_tournaments()]
        return page(request, "tournaments.html", events=events)

    @app.get("/tournaments/{tid}", response_class=HTMLResponse)
    async def tournament_detail(request: Request, tid: int):
        ev = db.get_tournament(tid)
        if not ev:
            raise HTTPException(404, "no such tournament")
        games = db.games(tournament_id=tid)
        done = sum(1 for g in games if g["finished_at"])
        standings = db.tournament_standings(tid)
        winner = standings[0]["student_id"] if (ev["status"] == "done" and standings) else None
        return page(request, "tournament.html", ev=ev, games=games, done=done,
                    standings=standings, winner=winner)

    @app.get("/games/{game_id}", response_class=HTMLResponse)
    async def game_detail(request: Request, game_id: str):
        game = db.get_game(game_id)
        if not game:
            raise HTTPException(404, "no such game")
        return page(request, "game.html", game=game,
                    scores=db.scores_for_game(game_id), turns=db.turns(game_id))

    # --- admin --------------------------------------------------------------
    @app.get("/admin/login", response_class=HTMLResponse)
    async def admin_login_form(request: Request, error: str = ""):
        return templates.TemplateResponse(request, "admin_login.html", {"error": error})

    @app.post("/admin/login")
    async def admin_login(request: Request, token: str = Form("")):
        if token != cfg["web"].get("admin_token"):
            return templates.TemplateResponse(request, "admin_login.html",
                                              {"error": "bad admin token"})
        resp = RedirectResponse("/admin", status_code=303)
        resp.set_cookie("admin_session", _session_cookie("admin"), httponly=True)
        return resp

    @app.get("/admin", response_class=HTMLResponse)
    async def admin_dashboard(request: Request, new_token: str = "", new_student: str = ""):
        require_admin(request)
        students = db.list_students()
        jobs = list(app.state.jobs.values())
        events = db.list_tournaments(10)
        limits = cfg["limits"]
        runner = cfg["runner"]
        tcfg = cfg["tournament"]
        return page(request, "admin.html", students=students, jobs=jobs, events=events,
                    limits=limits, runner=runner, tcfg=tcfg,
                    new_token=new_token, new_student=new_student)

    @app.post("/admin/students")
    async def admin_add_student(request: Request, name: str = Form(""), email: str = Form("")):
        require_admin(request)
        token = secrets.token_urlsafe(24)
        db.add_student(name, token, email=email or None)
        return RedirectResponse(f"/admin?new_student={name}&new_token={token}", status_code=303)

    @app.post("/admin/tournaments/run")
    async def admin_run_tournament(request: Request,
                                   label: str = Form(""),
                                   games_per_round: str = Form(""),
                                   table_size: str = Form(""),
                                   seed: str = Form("")):
        """Start a one-off full round-robin tournament in the background and land
        on its live results page (/tournaments/<id>)."""
        require_admin(request)
        rows = db.students_with_active_submissions()
        if not rows:
            raise HTTPException(400, "no active submissions yet")
        tcfg = cfg["tournament"]
        oo = tcfg.get("one_off") or {}

        def _int(v, dflt):
            try:
                return int(v) if v.strip() else dflt
            except ValueError:
                raise HTTPException(400, f"not a number: {v!r}")

        gpr = _int(games_per_round, int(oo.get("games_per_round", tcfg.get("games_per_round", 1))))
        ts = _int(table_size, int(oo.get("table_size", tcfg.get("table_size", 4))))
        seed_v = oo.get("seed")
        if seed.strip():
            try:
                seed_v = int(seed)
            except ValueError:
                raise HTTPException(400, "seed must be an integer (or blank)")
        label = label.strip() or time.strftime("Tournament %Y-%m-%d %H:%M")
        subs_dir = Path(cfg["paths"]["submissions_dir"])
        sources = {r["name"]: str(subs_dir / str(r["student_id"]) / str(r["submission_id"]))
                   for r in rows}
        tid = db.create_tournament(label, gpr, ts, seed_v)
        job_id = secrets.token_hex(8)
        app.state.jobs[job_id] = {"id": job_id, "status": "running", "tournament": tid,
                                  "players": sorted(sources)}

        def work():
            try:
                results = Tournament(cfg, db).run_tournament(
                    tid, sources, games_per_round=gpr, table_size=ts, seed=seed_v)
                db.set_tournament(tid, status="done", finished_at=time.time())
                app.state.jobs[job_id] = {"id": job_id, "status": "done", "tournament": tid,
                                          "games": len(results)}
            except Exception as exc:  # noqa: BLE001 - surfaced in the admin UI
                db.set_tournament(tid, status="error", error=repr(exc), finished_at=time.time())
                app.state.jobs[job_id] = {"id": job_id, "status": "error", "tournament": tid,
                                          "error": repr(exc)}

        threading.Thread(target=work, daemon=True).start()
        return RedirectResponse(f"/tournaments/{tid}", status_code=303)

    @app.post("/admin/rounds/run")
    async def admin_run_round(request: Request):
        require_admin(request)
        rows = db.students_with_active_submissions()
        if not rows:
            raise HTTPException(400, "no active submissions yet")
        subs_dir = Path(cfg["paths"]["submissions_dir"])
        sources = {r["name"]: str(subs_dir / str(r["student_id"]) / str(r["submission_id"]))
                   for r in rows}
        round_no = db.next_round_no()
        job_id = secrets.token_hex(8)
        app.state.jobs[job_id] = {"id": job_id, "status": "running", "round": round_no,
                                  "players": sorted(sources)}

        def work():
            try:
                results = Tournament(cfg, db).run_round(round_no, sources)
                app.state.jobs[job_id] = {"id": job_id, "status": "done", "round": round_no,
                                          "games": len(results),
                                          "winners": {r.game_id: r.winner for r in results}}
            except Exception as exc:  # noqa: BLE001 - surfaced in the admin UI
                app.state.jobs[job_id] = {"id": job_id, "status": "error", "round": round_no,
                                          "error": repr(exc)}

        threading.Thread(target=work, daemon=True).start()
        return RedirectResponse("/admin", status_code=303)

    @app.get("/admin/jobs/{job_id}")
    async def admin_job(request: Request, job_id: str):
        require_admin(request)
        job = app.state.jobs.get(job_id)
        if not job:
            raise HTTPException(404, "no such job")
        return JSONResponse(job)

    return app


app = create_app(load_config())
