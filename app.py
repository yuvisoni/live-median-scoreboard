"""
app.py

Flask backend server for the Live Median Scoreboard application.
Configured for both local execution and Vercel Serverless Python/Flask deployment:
  - Exports the Flask instance as `app`.
  - Isolates each visitor's scoreboard and replay state via signed session cookies.
  - Persists state in Upstash Redis (via env vars) when deployed serverlessly,
    falling back to per-session in-memory storage for local dev and tests.
  - Preserves all core Two-Heap operations in median_engine.py.
"""

import csv
import hashlib
import io
import os
import random
import re
import time
import uuid
from flask import Flask, jsonify, render_template, request, session

from median_engine import INT32_MAX, INT32_MIN, MedianEngine
from state_store import create_session_store

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DATA_PATH = os.path.join(BASE_DIR, "sample_data", "scores.txt")
SESSION_ID_RE = re.compile(r"^[a-f0-9]{32}$")
MAX_IMMEDIATE_REPLAY_SCORES = 10000
MAX_REPLAY_BATCH_SIZE = 2500

app = Flask(__name__)

# Protect signed session cookies using an environment-provided secret key.
_env_secret = (
    os.environ.get("FLASK_SECRET_KEY") or os.environ.get("SECRET_KEY") or ""
).strip()
if _env_secret:
    app.secret_key = _env_secret
else:
    _token_seed = (
        os.environ.get("UPSTASH_REDIS_REST_TOKEN")
        or os.environ.get("KV_REST_API_TOKEN")
        or "local-dev-median-scoreboard-secret"
    )
    app.secret_key = hashlib.sha256(f"msb:{_token_seed}".encode("utf-8")).hexdigest()

app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024  # Safe within Vercel's 4.5 MB request limit
app.config["SESSION_COOKIE_NAME"] = "msb_session"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = bool(
    os.environ.get("VERCEL") or os.environ.get("HTTPS_ONLY")
)

store = create_session_store()


def get_session_id():
    """Return a validated per-visitor session ID backed by signed Flask cookies."""
    sid = session.get("sid")
    if not isinstance(sid, str) or not SESSION_ID_RE.match(sid):
        sid = uuid.uuid4().hex
        session["sid"] = sid
    return sid


def parse_int32_strict(raw_value):
    """
    Parse and validate a signed 32-bit integer from JSON or text input.
    Rejects booleans, floats, NaN, empty values, and out-of-range integers.
    """
    if isinstance(raw_value, bool) or raw_value is None:
        raise ValueError("Score must be a valid 32-bit signed integer.")

    if isinstance(raw_value, int):
        value = raw_value
    elif isinstance(raw_value, float):
        raise ValueError("Floating-point values are not allowed; enter a signed integer.")
    elif isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            raise ValueError("Score cannot be empty.")
        if "." in text or "e" in text.lower():
            raise ValueError("Score must be a whole signed integer (no decimals or exponents).")
        try:
            value = int(text, 10)
        except ValueError as exc:
            raise ValueError(f"Invalid integer value: '{text}'.") from exc
    else:
        raise ValueError("Score must be a signed integer.")

    if value < INT32_MIN or value > INT32_MAX:
        raise ValueError(
            f"Score {value} is out of 32-bit signed integer range [{INT32_MIN}, {INT32_MAX}]."
        )

    return value


def parse_scores_from_text(content, filename="", allow_header=True):
    """
    Parse integer scores from .txt or .csv content.
    Supports:
      - One score per line
      - Comma-, semicolon-, or whitespace-separated tokens
      - Comment lines starting with '#'
      - Optional CSV header row on the first non-empty line (when allow_header=True)
    Returns (valid_scores, invalid_entries).
    """
    valid_scores = []
    invalid_entries = []
    is_csv = filename.lower().endswith(".csv")

    lines = content.splitlines()
    first_data_line_seen = False

    for line_num, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if is_csv:
            row = next(csv.reader(io.StringIO(stripped)))
            tokens = [cell.strip() for cell in row if cell.strip() != ""]
        else:
            normalized = stripped.replace(",", " ").replace(";", " ")
            tokens = normalized.split()

        if not tokens:
            continue

        if allow_header and not first_data_line_seen:
            first_data_line_seen = True
            has_any_int = False
            for tok in tokens:
                try:
                    parse_int32_strict(tok)
                    has_any_int = True
                    break
                except ValueError:
                    pass
            if not has_any_int:
                continue

        for token in tokens:
            try:
                parsed = parse_int32_strict(token)
                valid_scores.append(parsed)
            except ValueError as exc:
                if len(invalid_entries) < 20:
                    invalid_entries.append(
                        {"line": line_num, "value": token, "reason": str(exc)}
                    )

    return valid_scores, invalid_entries


def baseline_repeated_sort_median(scores):
    """
    Naive O(n^2 log n) baseline used ONLY for performance benchmarking
    against the Two-Heap engine. Never used for live scoreboard calculations.
    """
    collected = []
    last_median = None
    for score in scores:
        collected.append(score)
        ordered = sorted(collected)
        n = len(ordered)
        mid = n // 2
        if n % 2 == 1:
            last_median = ordered[mid]
        else:
            total_mid = ordered[mid - 1] + ordered[mid]
            last_median = total_mid // 2 if total_mid % 2 == 0 else total_mid / 2
    return last_median


@app.route("/")
def index():
    """Serve the main Live Median Scoreboard dashboard and initialize session cookie."""
    get_session_id()
    return render_template("index.html")


@app.route("/api/health", methods=["GET"])
def api_health():
    """Health check endpoint reporting storage backend without leaking credentials."""
    return jsonify(
        {
            "status": "ok",
            "storage": store.backend_name,
            "vercel": bool(os.environ.get("VERCEL")),
        }
    )


@app.route("/api/add-score", methods=["POST"])
def api_add_score():
    """Insert a single validated 32-bit signed integer score for the active session."""
    sid = get_session_id()
    payload = request.get_json(silent=True)
    if not payload or "score" not in payload:
        return jsonify({"error": "Missing 'score' field in request body."}), 400

    try:
        score = parse_int32_strict(payload["score"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    step, stats = store.add_scores(sid, [score])
    chart_series = store.get_chart_series(sid)

    return jsonify(
        {
            "status": "ok",
            "step": step,
            "stats": stats,
            "chart_series": chart_series,
        }
    )


@app.route("/api/replay", methods=["POST"])
def api_replay():
    """
    Process an uploaded .txt or .csv replay file (or the built-in sample dataset).
    Supports:
      - mode='prepare': Queues parsed scores in session storage for paced batched playback.
        Also supports `append=true` so large files (>4 MB) can be uploaded in chunks.
      - mode='immediate' (default): Sequentially inserts up to MAX_IMMEDIATE_REPLAY_SCORES
        scores in one call; larger files must use mode='prepare' + /api/replay/next batches.
    """
    sid = get_session_id()
    mode = (request.form.get("mode") or "").strip().lower()
    use_sample = (request.form.get("sample") or "").strip().lower() == "true"
    append_mode = (request.form.get("append") or "").strip().lower() == "true"
    chunk_text = None
    filename = (request.form.get("filename") or "").strip()

    if not mode and request.is_json:
        json_body = request.get_json(silent=True) or {}
        mode = str(json_body.get("mode", "")).strip().lower()
        use_sample = bool(json_body.get("sample", False))
        append_mode = bool(json_body.get("append", False))
        chunk_text = json_body.get("chunk_text")
        filename = str(json_body.get("filename", "")).strip()

    if use_sample:
        if not os.path.exists(SAMPLE_DATA_PATH):
            return jsonify({"error": "Sample dataset file not found on server."}), 404
        with open(SAMPLE_DATA_PATH, "r", encoding="utf-8") as fh:
            content = fh.read()
        filename = "scores.txt"
    elif isinstance(chunk_text, str):
        if not filename:
            filename = "upload.txt"
        lower_name = filename.lower()
        if not (lower_name.endswith(".txt") or lower_name.endswith(".csv")):
            return jsonify({"error": "Only .txt and .csv files are supported."}), 400
        content = chunk_text
    else:
        if "file" not in request.files:
            return jsonify({"error": "No replay file provided."}), 400
        uploaded = request.files["file"]
        filename = uploaded.filename or ""
        if not filename:
            return jsonify({"error": "Uploaded file has no filename."}), 400
        lower_name = filename.lower()
        if not (lower_name.endswith(".txt") or lower_name.endswith(".csv")):
            return jsonify({"error": "Only .txt and .csv files are supported."}), 400
        try:
            raw_bytes = uploaded.read()
            content = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            return jsonify({"error": "File must be UTF-8 encoded plain text or CSV."}), 400

    valid_scores, invalid_entries = parse_scores_from_text(
        content, filename, allow_header=(not append_mode)
    )
    if not valid_scores:
        if append_mode:
            replay_info = store.get_replay_status(sid)
            return jsonify(
                {
                    "status": "ready",
                    "filename": filename,
                    "total_queued": replay_info["total_queued"],
                    "invalid_count": len(invalid_entries),
                    "invalid_entries": invalid_entries,
                    "replay": replay_info,
                }
            )
        return (
            jsonify(
                {
                    "error": "No valid 32-bit signed integer scores found in file.",
                    "invalid_entries": invalid_entries,
                }
            ),
            400,
        )

    if mode == "prepare":
        replay_info = store.prepare_replay(sid, valid_scores, filename, append=append_mode)
        return jsonify(
            {
                "status": "ready",
                "filename": filename,
                "total_queued": replay_info["total_queued"],
                "invalid_count": len(invalid_entries),
                "invalid_entries": invalid_entries,
                "replay": replay_info,
            }
        )

    if len(valid_scores) > MAX_IMMEDIATE_REPLAY_SCORES:
        return (
            jsonify(
                {
                    "error": (
                        f"Immediate replay is limited to {MAX_IMMEDIATE_REPLAY_SCORES} scores per request. "
                        "Use mode='prepare' with /api/replay/next for larger datasets."
                    )
                }
            ),
            400,
        )

    start_time = time.perf_counter()
    store.stop_replay(sid)
    _, stats = store.add_scores(sid, valid_scores)
    chart_series = store.get_chart_series(sid)
    total = stats["total_scores"]
    recent_offset = max(0, total - 100)
    _, recent_history = store.get_history_page(sid, page=1, per_page=100, order="desc")
    recent_history.reverse()
    elapsed_ms = round((time.perf_counter() - start_time) * 1000, 3)

    return jsonify(
        {
            "status": "completed",
            "filename": filename,
            "total_processed": len(valid_scores),
            "invalid_count": len(invalid_entries),
            "invalid_entries": invalid_entries,
            "processing_time_ms": elapsed_ms,
            "stats": stats,
            "chart_series": chart_series,
            "recent_history": recent_history,
            "recent_offset": recent_offset,
        }
    )


@app.route("/api/replay/next", methods=["POST"])
def api_replay_next():
    """
    Advance the session's active replay queue by `batch_size` sequential insertions
    on the Python Two-Heap engine within serverless execution limits.
    """
    sid = get_session_id()
    payload = request.get_json(silent=True) or {}
    batch_size = payload.get("batch_size", 1)
    try:
        batch_size = int(batch_size)
    except (TypeError, ValueError):
        return jsonify({"error": "batch_size must be a positive integer."}), 400

    if batch_size < 1:
        batch_size = 1
    if batch_size > MAX_REPLAY_BATCH_SIZE:
        batch_size = MAX_REPLAY_BATCH_SIZE

    result = store.advance_replay(sid, batch_size)
    result["chart_series"] = store.get_chart_series(sid)
    return jsonify(result)


@app.route("/api/replay/stop", methods=["POST"])
def api_replay_stop():
    """Stop the active session's replay queue while preserving already inserted scores."""
    sid = get_session_id()
    stats, replay_info = store.stop_replay(sid)
    return jsonify({"status": "stopped", "stats": stats, "replay": replay_info})


@app.route("/api/stats", methods=["GET"])
def api_stats():
    """Return live scoreboard statistics and replay status for the active session."""
    sid = get_session_id()
    stats = store.get_stats(sid)
    replay_info = store.get_replay_status(sid)
    return jsonify({"stats": stats, "replay": replay_info})


@app.route("/api/history", methods=["GET"])
def api_history():
    """
    Return score insertion history for the active session.
    Supports optional `page`, `per_page`, `order` ('asc' or 'desc'), and `include_chart`.
    """
    sid = get_session_id()
    page_param = request.args.get("page")
    per_page_param = request.args.get("per_page")
    order = (request.args.get("order") or "asc").strip().lower()
    include_chart = request.args.get("include_chart", "0") == "1"

    if page_param is not None or per_page_param is not None:
        try:
            page = max(1, int(page_param or 1))
            per_page = min(500, max(1, int(per_page_param or 100)))
        except ValueError:
            return jsonify({"error": "Invalid pagination parameters."}), 400

        total, items = store.get_history_page(sid, page=page, per_page=per_page, order=order)
        total_pages = max(1, (total + per_page - 1) // per_page)
        response_data = {
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": total_pages,
            "history": items,
        }
    else:
        total, items = store.get_history_page(sid, order=order)
        response_data = {
            "total": total,
            "history": items,
        }

    if include_chart:
        response_data["chart_series"] = store.get_chart_series(sid)

    return jsonify(response_data)


@app.route("/api/clear", methods=["POST"])
def api_clear():
    """Completely reset heaps, history, statistics, and replay for ONLY the active session."""
    sid = get_session_id()
    stats, replay_info = store.clear_session(sid)

    return jsonify(
        {
            "status": "cleared",
            "stats": stats,
            "replay": replay_info,
            "history": [],
            "chart_series": [],
        }
    )


@app.route("/api/benchmark", methods=["POST"])
def api_benchmark():
    """
    Run a side-by-side performance benchmark comparing:
      1. Two-Heap MedianEngine (O(n log n) total)
      2. Repeated Sorting baseline (O(n^2 log n) total)
    Does NOT mutate any session's live scoreboard state.
    """
    payload = request.get_json(silent=True) or {}
    count = payload.get("count", 5000)
    try:
        count = int(count)
    except (TypeError, ValueError):
        return jsonify({"error": "Benchmark count must be an integer."}), 400

    max_allowed = 10000 if os.environ.get("VERCEL") else 100000
    if count < 100 or count > max_allowed:
        return (
            jsonify(
                {"error": f"Benchmark count must be between 100 and {max_allowed:,}."}
            ),
            400,
        )

    rng = random.Random(42)
    scores = [rng.randint(-100000, 100000) for _ in range(count)]

    bench_engine = MedianEngine()
    t0 = time.perf_counter()
    for s in scores:
        bench_engine.add_score(s, record_history=False)
    heap_median = bench_engine.get_median()
    heap_elapsed = time.perf_counter() - t0

    t1 = time.perf_counter()
    sort_median = baseline_repeated_sort_median(scores)
    sort_elapsed = time.perf_counter() - t1

    speedup = round(sort_elapsed / heap_elapsed, 2) if heap_elapsed > 0 else None

    return jsonify(
        {
            "total_scores": count,
            "two_heap_seconds": round(heap_elapsed, 6),
            "two_heap_ms": round(heap_elapsed * 1000, 3),
            "repeated_sort_seconds": round(sort_elapsed, 6),
            "repeated_sort_ms": round(sort_elapsed * 1000, 3),
            "speedup_factor": speedup,
            "medians_match": heap_median == sort_median,
            "final_median": heap_median,
        }
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
