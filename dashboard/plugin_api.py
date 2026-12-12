#!/usr/bin/env python3
"""Hermes Token Kullanım Panosu backend'i (OpenRouter Activity tarzı).

Veri: hermes home altındaki state.db (sessions + session_model_usage + messages).
Sadece okuma modunda açılır, Hermes'in verisine asla yazmaz. Ağ çağrısı yok,
kimlik bilgisi okumaz. Uçlar FastAPI router ile sunulur:
 /health /summary /sessions /logs  (monte: /api/plugins/hermes-usage-dashboard)
"""
import json, os, sqlite3, time
from datetime import datetime, timedelta
from urllib.parse import urlparse, parse_qs

PORT = 8777
HERMES_HOME = os.environ.get("HERMES_HOME") or os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "hermes")
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

def db_paths():
    out = []
    main = os.path.join(HERMES_HOME, "state.db")
    if os.path.exists(main):
        out.append(("default", main))
    prof = os.path.join(HERMES_HOME, "profiles")
    if os.path.isdir(prof):
        for name in sorted(os.listdir(prof)):
            p = os.path.join(prof, name, "state.db")
            if os.path.exists(p):
                out.append((name, p))
    return out

def connect(path):
    uri = "file:" + path.replace("\\", "/") + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=10)
        con.execute("PRAGMA query_only=1")
        return con
    except sqlite3.Error:
        con = sqlite3.connect(path, timeout=10)
        con.execute("PRAGMA query_only=1")
        return con

def day_start(ts):
    d = datetime.fromtimestamp(ts).astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return d.timestamp()

def fmt_day(ts):
    return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d")

def parse_params(q):
    def one(k, d=""):
        v = q.get(k, [d])
        return v[0] if v else d
    days = one("days", "30")
    p = {
        "days": None if days in ("", "all", "0") else int(days),
        "model": one("model"), "provider": one("provider"),
        "source": one("source"), "task": one("task"), "q": one("q"),
        "sort": one("sort", "started_at"), "dir": one("dir", "desc"),
        "page": max(1, int(one("page", "1"))), "per_page": min(200, max(5, int(one("per_page", "25")))),
        "tab": one("tab", "overview"),
    }
    return p

def where_clause(p, now, prev=False):
    """session_model_usage (alias u) + sessions (alias s) için filtre. prev=True ise bir önceki eşit uzunluklu dönem."""
    cond, args = [], []
    if p["days"]:
        span = p["days"] * 86400
        end = now if not prev else now - span
        start = end - span
        cond.append("u.first_seen >= ? AND u.first_seen < ?"); args += [start, end + 1 if not prev else end]
    if p["model"]:
        cond.append("u.model = ?"); args.append(p["model"])
    if p["provider"]:
        cond.append("u.billing_provider = ?"); args.append(p["provider"])
    if p["task"]:
        cond.append("u.task = ?"); args.append(p["task"])
    if p["source"]:
        cond.append("s.source = ?"); args.append(p["source"])
    return (" WHERE " + " AND ".join(cond)) if cond else "", args

TOK_COLS = "sum(u.api_call_count) req, sum(u.input_tokens) inp, sum(u.output_tokens) outp, " \
           "sum(u.cache_read_tokens) cread, sum(u.cache_write_tokens) cwrite, sum(u.reasoning_tokens) reason, " \
           "sum(u.estimated_cost_usd) cost"

def aggregate(con, p, now, prev=False):
    w, args = where_clause(p, now, prev)
    row = con.execute(
        f"SELECT {TOK_COLS} FROM session_model_usage u JOIN sessions s ON s.id=u.session_id{w}", args).fetchone()
    keys = ["req", "inp", "outp", "cread", "cwrite", "reason", "cost"]
    d = {k: (v or 0) for k, v in zip(keys, row)}
    d["tokens"] = d["inp"] + d["outp"] + d["cread"] + d["cwrite"]
    sw, sargs = where_clause(p, now, prev)
    # sessions tablosu u. aliası bekler; source filtresi için s. yeterli, tarih için started_at kullan
    scond, sa = [], []
    if p["days"]:
        span = p["days"] * 86400
        end = now if not prev else now - span
        scond.append("started_at >= ? AND started_at < ?"); sa += [end - span, end + 1 if not prev else end]
    if p["source"]:
        scond.append("source = ?"); sa.append(p["source"])
    if p["q"]:
        scond.append("(title LIKE ? OR id LIKE ? OR model LIKE ?)"); sa += [f"%{p['q']}%"] * 3
    sw2 = (" WHERE " + " AND ".join(scond)) if scond else ""
    srow = con.execute(
        f"SELECT count(*), coalesce(sum(message_count),0), coalesce(sum(tool_call_count),0) FROM sessions{sw2}", sa).fetchone()
    d["sessions"], d["messages"], d["tool_calls"] = srow[0], srow[1], srow[2]
    if p["model"] or p["provider"] or p["task"]:
        # Oturum sayısı da modele göre daralsın (istek tablosu üzerinden)
        drow = con.execute(
            f"SELECT count(distinct u.session_id) FROM session_model_usage u JOIN sessions s ON s.id=u.session_id{w}", args).fetchone()
        d["sessions"] = drow[0]
    return d

def daily_series(con, p, now):
    """Tokenları oturumun mesaj dağılımına göre güne yay (oturum günler arası uzunsa bile doğru)."""
    w, args = where_clause(p, now)
    rows = con.execute(
        "SELECT u.session_id, u.model, u.api_call_count, u.input_tokens, u.output_tokens,"
        " u.cache_read_tokens, u.cache_write_tokens, u.reasoning_tokens, u.estimated_cost_usd, u.first_seen"
        f" FROM session_model_usage u JOIN sessions s ON s.id=u.session_id{w}", args).fetchall()
    # oturum başına gün -> assistant mesaj sayısı
    weights = {}
    cur = con.execute("SELECT session_id, timestamp FROM messages WHERE role IN ('assistant','tool')")
    for sid, ts in cur.fetchall():
        key = (sid, fmt_day(ts))
        weights[key] = weights.get(key, 0) + 1
    per_session_total = {}
    for (sid, _d), c in weights.items():
        per_session_total[sid] = per_session_total.get(sid, 0) + c
    days_n = p["days"] or 90
    start_day = datetime.fromtimestamp(now - days_n * 86400).astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    labels = [(start_day + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days_n + 1)]
    models = sorted({r[1] for r in rows})
    by_model = {m: {d: {"req": 0, "tok": 0, "cost": 0.0, "inp": 0, "outp": 0, "cread": 0, "reason": 0} for d in labels} for m in models}
    breakdown = {d: {"inp": 0, "outp": 0, "cread": 0, "cwrite": 0, "reason": 0, "req": 0, "cost": 0.0} for d in labels}
    for sid, model, req, inp, outp, cread, cwrite, reason, cost, first_seen in rows:
        total_w = per_session_total.get(sid, 0)
        if total_w:
            dist = [(d, c / total_w) for (s, d), c in weights.items() if s == sid]
        else:
            dist = [(fmt_day(first_seen), 1.0)]
        for d, frac in dist:
            if d not in breakdown:
                continue
            b = breakdown[d]
            b["inp"] += inp * frac; b["outp"] += outp * frac; b["cread"] += cread * frac
            b["cwrite"] += cwrite * frac; b["reason"] += reason * frac
            b["req"] += req * frac; b["cost"] += (cost or 0) * frac
            m = by_model[model][d]
            m["req"] += req * frac; m["cost"] += (cost or 0) * frac
            m["tok"] += (inp + outp + cread + cwrite) * frac
            m["inp"] += inp * frac; m["outp"] += outp * frac; m["cread"] += cread * frac; m["reason"] += reason * frac
    return labels, models, by_model, breakdown

def group_rows(con, p, now, expr, label):
    w, args = where_clause(p, now)
    sql = (f"SELECT {expr} AS k, {TOK_COLS}, count(distinct u.session_id) sess "
           f"FROM session_model_usage u JOIN sessions s ON s.id=u.session_id{w} GROUP BY k ORDER BY req DESC")
    keys = ["req", "inp", "outp", "cread", "cwrite", "reason", "cost"]
    out = []
    for r in con.execute(sql, args).fetchall():
        d = {label: r[0] if r[0] not in (None, "") else "(boş)", "sessions": r[8]}
        d.update({k: (v or 0) for k, v in zip(keys, r[1:8])})
        d["tokens"] = d["inp"] + d["outp"] + d["cread"] + d["cwrite"]
        out.append(d)
    return out

def summary(p):
    now = time.time()
    paths = db_paths()
    if not paths:
        return {"error": "state.db bulunamadı: " + HERMES_HOME}
    prof_name, path = paths[0]
    con = connect(path)
    try:
        cur = aggregate(con, p, now)
        prev = aggregate(con, p, now, prev=True) if p["days"] else None
        labels, models, by_model, breakdown = daily_series(con, p, now)
        rng = con.execute("SELECT min(started_at), max(started_at) FROM sessions").fetchone()
        tools = [{"tool": r[0], "calls": r[1]} for r in con.execute(
            "SELECT tool_name, count(*) FROM messages WHERE tool_name IS NOT NULL GROUP BY tool_name ORDER BY 2 DESC LIMIT 15").fetchall()]
        heat = [[0] * 24 for _ in range(7)]
        for dow, hour, c in con.execute(
            "SELECT cast(strftime('%w', timestamp, 'localtime') AS INT), cast(strftime('%H', timestamp, 'localtime') AS INT), count(*)"
            " FROM messages GROUP BY 1, 2").fetchall():
            heat[(dow + 6) % 7][hour] = c  # Pazartesi=0
        meta_models = [r[0] for r in con.execute("SELECT DISTINCT model FROM session_model_usage ORDER BY 1").fetchall()]
        meta_prov = [r[0] for r in con.execute("SELECT DISTINCT billing_provider FROM session_model_usage ORDER BY 1").fetchall()]
        meta_src = [r[0] for r in con.execute("SELECT DISTINCT source FROM sessions ORDER BY 1").fetchall()]
        meta_task = [r[0] for r in con.execute("SELECT DISTINCT task FROM session_model_usage ORDER BY 1").fetchall()]
        top_sessions = []
        for r in con.execute(
            "SELECT s.id, s.title, s.source, s.model, s.started_at, s.message_count, s.tool_call_count,"
            " s.input_tokens+s.output_tokens+s.cache_read_tokens+s.cache_write_tokens AS tok, s.estimated_cost_usd"
            " FROM sessions s ORDER BY tok DESC LIMIT 10").fetchall():
            top_sessions.append({"id": r[0], "title": r[1] or r[0][:28], "source": r[2], "model": r[3],
                                 "started_at": r[4], "messages": r[5], "tool_calls": r[6], "tokens": r[7] or 0, "cost": r[8] or 0})
        prompt_tok = cur["inp"] + cur["cread"] + cur["cwrite"]
        return {
            "profile": prof_name, "generated_at": now,
            "range": {"min": rng[0], "max": rng[1]},
            "current": cur, "previous": prev,
            "cache_hit_rate": (cur["cread"] / prompt_tok) if prompt_tok else 0,
            "blended_per_1m": (cur["cost"] / cur["tokens"] * 1e6) if cur["tokens"] else 0,
            "labels": labels, "models": models, "by_model": by_model, "breakdown": breakdown,
            "by_model_table": group_rows(con, p, now, "u.model", "model"),
            "by_provider": group_rows(con, p, now, "u.billing_provider", "provider"),
            "by_source": group_rows(con, p, now, "s.source", "source"),
            "by_task": group_rows(con, p, now, "u.task", "task"),
            "tools": tools, "heatmap": heat, "top_sessions": top_sessions,
            "meta": {"models": meta_models, "providers": meta_prov, "sources": meta_src, "tasks": meta_task},
        }
    finally:
        con.close()

def sessions_list(p):
    now = time.time()
    _n, path = db_paths()[0]
    con = connect(path)
    try:
        cond, args = [], []
        if p["days"]:
            cond.append("started_at >= ?"); args.append(now - p["days"] * 86400)
        if p["source"]:
            cond.append("source = ?"); args.append(p["source"])
        if p["model"]:
            cond.append("model = ?"); args.append(p["model"])
        if p["q"]:
            cond.append("(title LIKE ? OR id LIKE ?)"); args += [f"%{p['q']}%"] * 2
        w = (" WHERE " + " AND ".join(cond)) if cond else ""
        total = con.execute(f"SELECT count(*) FROM sessions{w}", args).fetchone()[0]
        allowed = {"started_at", "message_count", "tool_call_count", "input_tokens", "estimated_cost_usd"}
        sort = p["sort"] if p["sort"] in allowed else "started_at"
        direction = "ASC" if p["dir"] == "asc" else "DESC"
        off = (p["page"] - 1) * p["per_page"]
        rows = []
        for r in con.execute(
            f"SELECT id,title,source,model,started_at,ended_at,message_count,tool_call_count,"
            f"input_tokens,output_tokens,cache_read_tokens,cache_write_tokens,reasoning_tokens,estimated_cost_usd,cost_status"
            f" FROM sessions{w} ORDER BY {sort} {direction} LIMIT ? OFFSET ?", args + [p["per_page"], off]).fetchall():
            rows.append({"id": r[0], "title": r[1], "source": r[2], "model": r[3], "started_at": r[4], "ended_at": r[5],
                         "messages": r[6], "tool_calls": r[7], "input": r[8] or 0, "output": r[9] or 0,
                         "cache_read": r[10] or 0, "cache_write": r[11] or 0, "reasoning": r[12] or 0,
                         "tokens": (r[8] or 0) + (r[9] or 0) + (r[10] or 0) + (r[11] or 0),
                         "cost": r[13] or 0, "cost_status": r[14]})
        return {"total": total, "page": p["page"], "per_page": p["per_page"], "rows": rows}
    finally:
        con.close()

def usage_logs(p):
    now = time.time()
    _n, path = db_paths()[0]
    con = connect(path)
    try:
        w, args = where_clause(p, now)
        cond = w
        extra = []
        if p["q"]:
            extra.append("(s.title LIKE ? OR u.session_id LIKE ? OR u.model LIKE ?)")
            args += [f"%{p['q']}%"] * 3
        if extra:
            cond = (cond + " AND " if cond else " WHERE ") + " AND ".join(extra)
        total = con.execute(f"SELECT count(*) FROM session_model_usage u JOIN sessions s ON s.id=u.session_id{cond}", args).fetchone()[0]
        off = (p["page"] - 1) * p["per_page"]
        rows = []
        for r in con.execute(
            "SELECT u.first_seen,u.last_seen,u.model,u.billing_provider,u.task,u.api_call_count,u.input_tokens,u.output_tokens,"
            "u.cache_read_tokens,u.cache_write_tokens,u.reasoning_tokens,u.estimated_cost_usd,s.title,s.source,u.session_id"
            f" FROM session_model_usage u JOIN sessions s ON s.id=u.session_id{cond} ORDER BY u.first_seen DESC LIMIT ? OFFSET ?",
            args + [p["per_page"], off]).fetchall():
            rows.append({"first_seen": r[0], "last_seen": r[1], "model": r[2], "provider": r[3], "task": r[4],
                         "requests": r[5], "input": r[6] or 0, "output": r[7] or 0, "cache_read": r[8] or 0,
                         "cache_write": r[9] or 0, "reasoning": r[10] or 0, "cost": r[11] or 0,
                         "title": r[12], "source": r[13], "session_id": r[14],
                         "tokens": (r[6] or 0) + (r[7] or 0) + (r[8] or 0) + (r[9] or 0)})
        return {"total": total, "page": p["page"], "per_page": p["per_page"], "rows": rows}
    finally:
        con.close()

def export_csv(p):
    now = time.time()
    _n, path = db_paths()[0]
    con = connect(path)
    try:
        w, args = where_clause(p, now)
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(["first_seen", "model", "provider", "task", "source", "session_title", "requests",
                     "input_tokens", "output_tokens", "cache_read", "cache_write", "reasoning", "estimated_cost_usd"])
        for r in con.execute(
            "SELECT u.first_seen,u.model,u.billing_provider,u.task,s.source,s.title,u.api_call_count,u.input_tokens,"
            "u.output_tokens,u.cache_read_tokens,u.cache_write_tokens,u.reasoning_tokens,u.estimated_cost_usd"
            f" FROM session_model_usage u JOIN sessions s ON s.id=u.session_id{w} ORDER BY u.first_seen DESC", args).fetchall():
            wr.writerow([datetime.fromtimestamp(r[0]).isoformat() if r[0] else ""] + list(r[1:]))
        return buf.getvalue()
    finally:
        con.close()

# --- Hermes plugin adapter (FastAPI router, mounted at /api/plugins/hermes-usage-dashboard) ---
try:
    from fastapi import APIRouter
    router = APIRouter()

    def _params(days=30, model="", provider="", source="", task="", q="",
                page=1, per_page=25, sort="started_at", dir="desc"):
        return {"days": None if str(days) in ("", "all", "0") else int(days),
                "model": model, "provider": provider, "source": source, "task": task, "q": q,
                "sort": sort, "dir": dir, "page": max(1, int(page)),
                "per_page": min(200, max(5, int(per_page))), "tab": "overview"}

    @router.get("/health")
    def health():
        return {"ok": True, "hermes_home": HERMES_HOME, "dbs": [n for n, _ in db_paths()]}

    @router.get("/summary")
    def summary_ep(days: int = 30, model: str = "", provider: str = "", source: str = "", task: str = "", q: str = ""):
        return summary(_params(days=days, model=model, provider=provider, source=source, task=task, q=q))

    @router.get("/sessions")
    def sessions_ep(days: int = 30, model: str = "", source: str = "", q: str = "",
                    page: int = 1, per_page: int = 25, sort: str = "started_at", dir: str = "desc"):
        return sessions_list(_params(days=days, model=model, source=source, q=q,
                                     page=page, per_page=per_page, sort=sort, dir=dir))

    @router.get("/logs")
    def logs_ep(days: int = 30, model: str = "", provider: str = "", source: str = "", task: str = "", q: str = "",
                page: int = 1, per_page: int = 25):
        return usage_logs(_params(days=days, model=model, provider=provider, source=source,
                                  task=task, q=q, page=page, per_page=per_page))
except Exception:  # FastAPI yoksa modül yine de import edilebilir kalsın (fonksiyonlar saf mantık)
    router = None

