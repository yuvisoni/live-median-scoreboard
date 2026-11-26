"""
state_store.py

Session-isolated persistent state layer for the Live Median Scoreboard.
Supports:
  1. Upstash Redis REST storage (via UPSTASH_REDIS_REST_URL / UPSTASH_REDIS_REST_TOKEN
     or Vercel Marketplace KV_REST_API_URL / KV_REST_API_TOKEN) for serverless
     deployments on Vercel.
  2. Thread-safe in-memory per-session fallback for local development and tests.

Preserves median_engine.py completely intact without altering any heap logic.
"""

import base64
import json
import os
import threading
import zlib

from median_engine import MedianEngine

SESSION_TTL_SECONDS = 86400  # 24 hours
REDIS_CHUNK_SIZE = 2500


def _compress_json(obj):
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    compressed = zlib.compress(raw, level=1)
    return base64.b64encode(compressed).decode("ascii")


def _decompress_json(payload):
    if isinstance(payload, bytes):
        payload = payload.decode("ascii")
    raw = zlib.decompress(base64.b64decode(payload))
    return json.loads(raw.decode("utf-8"))


def _sample_indices(total, max_points):
    """Compute evenly spaced indices [0 .. total-1] always including first and last."""
    if total <= max_points:
        return list(range(total))
    indices = []
    step = (total - 1) / (max_points - 1)
    last_idx = -1
    i = 0
    while i < max_points:
        idx = int(i * step)
        if idx >= total:
            idx = total - 1
        if idx != last_idx:
            indices.append(idx)
            last_idx = idx
        i += 1
    if last_idx != total - 1:
        indices.append(total - 1)
    return indices


class InMemorySessionStore:
    """
    Thread-safe per-session in-memory storage for local development and unit tests.
    Each session_id receives an isolated MedianEngine and replay queue.
    """

    backend_name = "memory"

    def __init__(self):
        self._lock = threading.RLock()
        self._sessions = {}

    def _get_or_create_session(self, session_id):
        sess = self._sessions.get(session_id)
        if sess is None:
            sess = {
                "engine": MedianEngine(),
                "replay": {
                    "queue": [],
                    "cursor": 0,
                    "total_queued": 0,
                    "source_name": None,
                },
            }
            self._sessions[session_id] = sess
        return sess

    def get_stats(self, session_id):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            return sess["engine"].get_stats()

    def add_scores(self, session_id, scores):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            eng = sess["engine"]
            last_step = None
            for score in scores:
                last_step = eng.add_score(score)
            return last_step, eng.get_stats()

    def get_history_page(self, session_id, page=None, per_page=None, order="asc"):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            eng = sess["engine"]
            total = eng.total_scores
            if page is not None or per_page is not None:
                p = max(1, int(page or 1))
                pp = min(500, max(1, int(per_page or 100)))
                if order == "desc":
                    start_rev = (p - 1) * pp
                    end_idx = max(0, total - start_rev)
                    start_idx = max(0, end_idx - pp)
                    items = eng.get_history(offset=start_idx, limit=end_idx - start_idx)
                    items.reverse()
                else:
                    offset = (p - 1) * pp
                    items = eng.get_history(offset=offset, limit=pp)
                return total, items

            items = eng.get_history()
            if order == "desc":
                items.reverse()
            return total, items

    def get_chart_series(self, session_id, max_points=1200):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            return sess["engine"].get_chart_series(max_points=max_points)

    def get_replay_status(self, session_id):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            rep = sess["replay"]
            remaining = max(0, len(rep["queue"]) - rep["cursor"])
            return {
                "active": remaining > 0,
                "processed": rep["cursor"],
                "remaining": remaining,
                "total_queued": rep["total_queued"],
                "source_name": rep["source_name"],
            }

    def prepare_replay(self, session_id, scores, source_name, append=False):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            rep = sess["replay"]
            if append and rep["total_queued"] > 0:
                rep["queue"].extend(scores)
                rep["total_queued"] += len(scores)
            else:
                rep["queue"] = list(scores)
                rep["cursor"] = 0
                rep["total_queued"] = len(scores)
                rep["source_name"] = source_name
            return self.get_replay_status(session_id)

    def advance_replay(self, session_id, batch_size):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            rep = sess["replay"]
            eng = sess["engine"]
            queue = rep["queue"]
            cursor = rep["cursor"]
            total_queued = rep["total_queued"]

            if cursor >= len(queue):
                return {
                    "status": "done",
                    "processed_in_batch": 0,
                    "steps": [],
                    "stats": eng.get_stats(),
                    "replay": self.get_replay_status(session_id),
                }

            end_idx = min(len(queue), cursor + batch_size)
            steps = []
            for idx in range(cursor, end_idx):
                step = eng.add_score(queue[idx])
                if batch_size <= 50 or idx == end_idx - 1:
                    steps.append(step)

            rep["cursor"] = end_idx
            remaining = max(0, total_queued - end_idx)
            done = remaining == 0
            if done:
                rep["queue"] = []
                rep["cursor"] = 0
                rep["total_queued"] = 0
                rep["source_name"] = None

            return {
                "status": "done" if done else "playing",
                "processed_in_batch": end_idx - cursor,
                "steps": steps,
                "stats": eng.get_stats(),
                "replay": {
                    "active": not done,
                    "processed": end_idx,
                    "remaining": remaining,
                    "total_queued": total_queued,
                },
            }

    def stop_replay(self, session_id):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            sess["replay"] = {
                "queue": [],
                "cursor": 0,
                "total_queued": 0,
                "source_name": None,
            }
            return sess["engine"].get_stats(), self.get_replay_status(session_id)

    def clear_session(self, session_id):
        with self._lock:
            sess = self._get_or_create_session(session_id)
            sess["engine"].clear()
            sess["replay"] = {
                "queue": [],
                "cursor": 0,
                "total_queued": 0,
                "source_name": None,
            }
            return sess["engine"].get_stats(), self.get_replay_status(session_id)


class UpstashRedisSessionStore:
    """
    Serverless shared persistent session store backed by Upstash Redis REST API.
    Maintains compressed Two-Heap state and append-only Redis list history per session.
    """

    backend_name = "upstash_redis"

    def __init__(self, url, token, client=None):
        if client is not None:
            self._redis = client
        else:
            from upstash_redis import Redis

            self._redis = Redis(url=url, token=token)

    def _keys(self, session_id):
        prefix = f"msb:s:{session_id}"
        return {
            "heaps": f"{prefix}:heaps",
            "hist": f"{prefix}:hist",
            "rmeta": f"{prefix}:rmeta",
            "rqueue": f"{prefix}:rqueue",
        }

    def _hydrate_engine(self, raw_heaps):
        eng = MedianEngine()
        if not raw_heaps:
            return eng
        data = _decompress_json(raw_heaps)
        eng.lower_half = data["lower_half"]
        eng.upper_half = data["upper_half"]
        eng.lower_size = data["lower_size"]
        eng.upper_size = data["upper_size"]
        eng.total_scores = data["total_scores"]
        eng.latest_score = data["latest_score"]
        eng.current_median = data["current_median"]
        return eng

    def _serialize_engine(self, eng):
        return _compress_json(
            {
                "lower_half": eng.lower_half,
                "upper_half": eng.upper_half,
                "lower_size": eng.lower_size,
                "upper_size": eng.upper_size,
                "total_scores": eng.total_scores,
                "latest_score": eng.latest_score,
                "current_median": eng.current_median,
            }
        )

    def _persist_engine_and_history(self, keys, eng):
        pipe = self._redis.pipeline()
        pipe.set(keys["heaps"], self._serialize_engine(eng), ex=SESSION_TTL_SECONDS)
        if eng._history:
            serialized_entries = [
                json.dumps([item[0], item[1], item[2]], separators=(",", ":"))
                for item in eng._history
            ]
            for i in range(0, len(serialized_entries), REDIS_CHUNK_SIZE):
                chunk = serialized_entries[i : i + REDIS_CHUNK_SIZE]
                pipe.rpush(keys["hist"], *chunk)
            pipe.expire(keys["hist"], SESSION_TTL_SECONDS)
        pipe.exec()

    def get_stats(self, session_id):
        keys = self._keys(session_id)
        raw_heaps = self._redis.get(keys["heaps"])
        eng = self._hydrate_engine(raw_heaps)
        return eng.get_stats()

    def add_scores(self, session_id, scores):
        keys = self._keys(session_id)
        raw_heaps = self._redis.get(keys["heaps"])
        eng = self._hydrate_engine(raw_heaps)

        last_step = None
        for score in scores:
            last_step = eng.add_score(score)

        self._persist_engine_and_history(keys, eng)
        return last_step, eng.get_stats()

    def get_history_page(self, session_id, page=None, per_page=None, order="asc"):
        keys = self._keys(session_id)
        total = int(self._redis.llen(keys["hist"]) or 0)
        if total == 0:
            return 0, []

        if page is not None or per_page is not None:
            p = max(1, int(page or 1))
            pp = min(500, max(1, int(per_page or 100)))
            if order == "desc":
                start_rev = (p - 1) * pp
                end_idx = max(0, total - start_rev) - 1
                start_idx = max(0, total - start_rev - pp)
                if end_idx < start_idx:
                    return total, []
                raw_items = self._redis.lrange(keys["hist"], start_idx, end_idx)
                raw_items.reverse()
            else:
                start_idx = (p - 1) * pp
                end_idx = min(total - 1, start_idx + pp - 1)
                if start_idx >= total:
                    return total, []
                raw_items = self._redis.lrange(keys["hist"], start_idx, end_idx)
        else:
            raw_items = self._redis.lrange(keys["hist"], 0, -1)
            if order == "desc":
                raw_items.reverse()

        items = []
        for raw in raw_items:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            items.append(
                {"insertion": parsed[0], "score": parsed[1], "median": parsed[2]}
            )
        return total, items

    def get_chart_series(self, session_id, max_points=1200):
        keys = self._keys(session_id)
        total = int(self._redis.llen(keys["hist"]) or 0)
        if total == 0:
            return []

        if total <= max_points:
            raw_items = self._redis.lrange(keys["hist"], 0, -1)
        else:
            indices = _sample_indices(total, max_points)
            pipe = self._redis.pipeline()
            for idx in indices:
                pipe.lindex(keys["hist"], idx)
            raw_items = pipe.exec()

        series = []
        for raw in raw_items:
            if raw is None:
                continue
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            series.append({"x": parsed[0], "y": parsed[2], "score": parsed[1]})
        return series

    def _parse_replay_meta(self, raw_meta):
        if not raw_meta:
            return {"cursor": 0, "total_queued": 0, "source_name": None}
        if isinstance(raw_meta, str):
            return json.loads(raw_meta)
        return raw_meta

    def get_replay_status(self, session_id):
        keys = self._keys(session_id)
        meta = self._parse_replay_meta(self._redis.get(keys["rmeta"]))
        cursor = int(meta.get("cursor", 0))
        total_queued = int(meta.get("total_queued", 0))
        remaining = max(0, total_queued - cursor)
        return {
            "active": remaining > 0,
            "processed": cursor,
            "remaining": remaining,
            "total_queued": total_queued,
            "source_name": meta.get("source_name"),
        }

    def prepare_replay(self, session_id, scores, source_name, append=False):
        keys = self._keys(session_id)
        pipe = self._redis.pipeline()

        if append:
            meta = self._parse_replay_meta(self._redis.get(keys["rmeta"]))
            new_total = int(meta.get("total_queued", 0)) + len(scores)
            new_meta = {
                "cursor": int(meta.get("cursor", 0)),
                "total_queued": new_total,
                "source_name": meta.get("source_name") or source_name,
            }
        else:
            pipe.delete(keys["rqueue"])
            new_meta = {
                "cursor": 0,
                "total_queued": len(scores),
                "source_name": source_name,
            }

        str_scores = [str(s) for s in scores]
        for i in range(0, len(str_scores), REDIS_CHUNK_SIZE):
            chunk = str_scores[i : i + REDIS_CHUNK_SIZE]
            pipe.rpush(keys["rqueue"], *chunk)

        pipe.set(keys["rmeta"], json.dumps(new_meta), ex=SESSION_TTL_SECONDS)
        pipe.expire(keys["rqueue"], SESSION_TTL_SECONDS)
        pipe.exec()

        return {
            "active": new_meta["total_queued"] - new_meta["cursor"] > 0,
            "processed": new_meta["cursor"],
            "remaining": max(0, new_meta["total_queued"] - new_meta["cursor"]),
            "total_queued": new_meta["total_queued"],
            "source_name": new_meta["source_name"],
        }

    def advance_replay(self, session_id, batch_size):
        keys = self._keys(session_id)
        pipe = self._redis.pipeline()
        pipe.get(keys["rmeta"])
        pipe.get(keys["heaps"])
        raw_meta, raw_heaps = pipe.exec()

        meta = self._parse_replay_meta(raw_meta)
        eng = self._hydrate_engine(raw_heaps)
        cursor = int(meta.get("cursor", 0))
        total_queued = int(meta.get("total_queued", 0))

        if cursor >= total_queued or total_queued == 0:
            return {
                "status": "done",
                "processed_in_batch": 0,
                "steps": [],
                "stats": eng.get_stats(),
                "replay": {
                    "active": False,
                    "processed": cursor,
                    "remaining": 0,
                    "total_queued": total_queued,
                },
            }

        end_idx = min(total_queued, cursor + batch_size)
        raw_batch = self._redis.lrange(keys["rqueue"], cursor, end_idx - 1)
        batch_scores = [int(x) for x in raw_batch]

        steps = []
        for idx, score in enumerate(batch_scores):
            step = eng.add_score(score)
            if batch_size <= 50 or idx == len(batch_scores) - 1:
                steps.append(step)

        actual_end = cursor + len(batch_scores)
        remaining = max(0, total_queued - actual_end)
        done = remaining == 0

        # Persist heaps, history, and updated replay cursor atomically in one pipeline
        save_pipe = self._redis.pipeline()
        save_pipe.set(keys["heaps"], self._serialize_engine(eng), ex=SESSION_TTL_SECONDS)
        if eng._history:
            serialized_entries = [
                json.dumps([item[0], item[1], item[2]], separators=(",", ":"))
                for item in eng._history
            ]
            for i in range(0, len(serialized_entries), REDIS_CHUNK_SIZE):
                chunk = serialized_entries[i : i + REDIS_CHUNK_SIZE]
                save_pipe.rpush(keys["hist"], *chunk)
            save_pipe.expire(keys["hist"], SESSION_TTL_SECONDS)

        if done:
            save_pipe.delete(keys["rmeta"], keys["rqueue"])
        else:
            new_meta = {
                "cursor": actual_end,
                "total_queued": total_queued,
                "source_name": meta.get("source_name"),
            }
            save_pipe.set(keys["rmeta"], json.dumps(new_meta), ex=SESSION_TTL_SECONDS)
            save_pipe.expire(keys["rqueue"], SESSION_TTL_SECONDS)

        save_pipe.exec()

        return {
            "status": "done" if done else "playing",
            "processed_in_batch": len(batch_scores),
            "steps": steps,
            "stats": eng.get_stats(),
            "replay": {
                "active": not done,
                "processed": actual_end,
                "remaining": remaining,
                "total_queued": total_queued,
            },
        }

    def stop_replay(self, session_id):
        keys = self._keys(session_id)
        pipe = self._redis.pipeline()
        pipe.delete(keys["rmeta"], keys["rqueue"])
        pipe.get(keys["heaps"])
        results = pipe.exec()
        eng = self._hydrate_engine(results[1] if len(results) > 1 else None)
        return eng.get_stats(), {
            "active": False,
            "processed": 0,
            "remaining": 0,
            "total_queued": 0,
            "source_name": None,
        }

    def clear_session(self, session_id):
        keys = self._keys(session_id)
        self._redis.delete(keys["heaps"], keys["hist"], keys["rmeta"], keys["rqueue"])
        empty_eng = MedianEngine()
        return empty_eng.get_stats(), {
            "active": False,
            "processed": 0,
            "remaining": 0,
            "total_queued": 0,
            "source_name": None,
        }


def create_session_store():
    """
    Create the configured session store from environment variables.
    Supports Upstash Redis REST credentials (UPSTASH_REDIS_REST_* or Vercel KV_REST_API_*),
    falling back to InMemorySessionStore when not configured.
    """
    url = (
        os.environ.get("UPSTASH_REDIS_REST_URL")
        or os.environ.get("KV_REST_API_URL")
        or ""
    ).strip()
    token = (
        os.environ.get("UPSTASH_REDIS_REST_TOKEN")
        or os.environ.get("KV_REST_API_TOKEN")
        or ""
    ).strip()

    if url and token:
        return UpstashRedisSessionStore(url=url, token=token)

    return InMemorySessionStore()
