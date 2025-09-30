#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.parse import urlparse, parse_qs, unquote
from datetime import datetime

# ---------- Paths ----------
DATA_DIR = os.path.join(os.path.dirname(__file__), "sample_data")
PAPERS_PATH = os.path.join(DATA_DIR, "papers.json")

# ---------- Utils ----------
def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def load_json_safe(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception:
        return default

def canonical_id(pid: str) -> str:
    """Normalize arxiv_id:
    - If it's a full URL like https://arxiv.org/abs/1909.03550v1 -> return last segment '1909.03550v1'
    - Otherwise return as-is.
    """
    if not isinstance(pid, str):
        return ""
    for prefix in ("http://arxiv.org/abs/", "https://arxiv.org/abs/"):
        if pid.startswith(prefix):
            return pid[len(prefix):]
    # Also tolerate URLs with trailing slashes
    for prefix in ("http://arxiv.org/abs", "https://arxiv.org/abs"):
        if pid.startswith(prefix + "/"):
            return pid[len(prefix) + 1:]
    return pid

def compute_stats_from_papers(papers):
    """Compute stats on the fly from abstracts so the JSON shape matches the spec."""
    total_papers = len(papers)
    words = []
    categories = {}
    for p in papers:
        # category distribution
        for c in p.get("categories", []):
            categories[c] = categories.get(c, 0) + 1
        # word stats from abstract
        abstract = (p.get("abstract") or "")
        tokens = re.findall(r"[A-Za-z0-9]+", abstract.lower())
        words.extend(tokens)

    total_words = len(words)
    unique_words = len(set(words))
    # top 10 words
    freq = {}
    for w in words:
        freq[w] = freq.get(w, 0) + 1
    top_10 = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    return {
        "total_papers": total_papers,
        "total_words": total_words,
        "unique_words": unique_words,
        "top_10_words": [{"word": w, "frequency": c} for w, c in top_10],
        "category_distribution": categories,
    }

# ---------- Server ----------
class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True  # simple concurrency (>=10 concurrent requests)

class ArxivHandler(BaseHTTPRequestHandler):
    server_version = "ArxivHTTP/1.0"

    # --- helpers ---
    def _write_json(self, status_code, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _log(self, code, extra=""):
        stamp = now_str()
        status_word = "OK" if 200 <= code < 300 else ""
        suffix = f" {extra}".rstrip()
        print(f"[{stamp}] {self.command} {self.path} - {code} {status_word}{suffix}", flush=True)

    # --- router ---
    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/papers":
                return self.handle_list_papers()

            if path.startswith("/papers/"):
                # Support URL-encoded arxiv_id in the path
                raw_id = path[len("/papers/"):]
                arxiv_id = unquote(raw_id)
                if not arxiv_id:
                    self._write_json(404, {"error": "Paper ID not provided"})
                    self._log(404)
                    return
                return self.handle_get_paper(arxiv_id)

            if path == "/search":
                return self.handle_search(qs)

            if path == "/stats":
                return self.handle_stats()

            # Not found
            self._write_json(404, {"error": "Endpoint not found"})
            self._log(404)
        except Exception as e:
            # Server error with JSON body
            self._write_json(500, {"error": "Internal server error", "detail": str(e)})
            self._log(500)
            traceback.print_exc()

    # --- endpoints ---
    def handle_list_papers(self):
        papers = self.server.context["papers"]
        self._write_json(200, papers)
        self._log(200, f" ({len(papers)} results)")

    def handle_get_paper(self, requested_id):
        by_id = self.server.context["papers_by_id"]
        # Try both canonical and original keys
        cid = canonical_id(requested_id)
        paper = by_id.get(cid) or by_id.get(requested_id)
        if not paper:
            self._write_json(404, {"error": f"Paper '{requested_id}' not found"})
            self._log(404)
            return
        self._write_json(200, paper)
        self._log(200)

    def handle_search(self, qs):
        # Validate query
        if "q" not in qs or not qs["q"]:
            self._write_json(400, {"error": "Missing 'q' parameter"})
            self._log(400)
            return
        query = qs["q"][0].strip()
        if not query:
            self._write_json(400, {"error": "Empty query"})
            self._log(400)
            return

        terms = [t.lower() for t in re.findall(r"[A-Za-z0-9]+", query)]
        if not terms:
            self._write_json(400, {"error": "Malformed query"})
            self._log(400)
            return

        results = []
        for p in self.server.context["papers"]:
            title = (p.get("title") or "").lower()
            abstract = (p.get("abstract") or "").lower()

            # must contain all terms in title or abstract
            contains_all = all((t in title) or (t in abstract) for t in terms)
            if not contains_all:
                continue

            # frequency-based match score
            def term_freq(text, t):
                return len(re.findall(re.escape(t), text))

            score = sum(term_freq(title, t) + term_freq(abstract, t) for t in terms)

            matches_in = []
            if any(t in title for t in terms):
                matches_in.append("title")
            if any(t in abstract for t in terms):
                matches_in.append("abstract")

            results.append({
                "arxiv_id": p.get("arxiv_id"),
                "title": p.get("title"),
                "match_score": score,
                "matches_in": matches_in
            })

        results.sort(key=lambda r: (-r["match_score"], r["arxiv_id"] or ""))
        payload = {"query": query, "results": results}
        self._write_json(200, payload)
        self._log(200, f" ({len(results)} results)")

    def handle_stats(self):
        # Always compute to match the assignment's required JSON shape
        stats = compute_stats_from_papers(self.server.context["papers"])
        self._write_json(200, stats)
        self._log(200)

# ---------- Bootstrapping ----------
class ArxivServer(ThreadingHTTPServer):
    def __init__(self, server_address, RequestHandlerClass, context):
        super().__init__(server_address, RequestHandlerClass)
        self.context = context

def build_context():
    papers = load_json_safe(PAPERS_PATH, default=[])
    if not isinstance(papers, list):
        papers = []

    # Build index; support both canonical ID and original arxiv_id as keys
    by_id = {}
    for p in papers:
        pid = p.get("arxiv_id")
        if not pid:
            continue
        cid = canonical_id(pid)
        if cid:
            by_id[cid] = p
        by_id[pid] = p  # keep original as well to be permissive

    return {"papers": papers, "papers_by_id": by_id}

def parse_port(argv):
    default_port = 8080
    if len(argv) < 2:
        return default_port
    try:
        port = int(argv[1])
        return port
    except ValueError:
        print("Invalid port argument. Using default 8080.", file=sys.stderr)
        return default_port

def main():
    port = parse_port(sys.argv)
    context = build_context()
    host = ("", port)
    server = ArxivServer(host, ArxivHandler, context)

    print(f"Starting ArXiv API server on port {port}")
    print(f"Access at: http://localhost:{port}\n")
    print("Available endpoints:")
    print("  GET /papers")
    print("  GET /papers/{arxiv_id}    (use canonical id, e.g., 1909.03550v1)")
    print("  GET /search?q={query}")
    print("  GET /stats\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()

if __name__ == "__main__":
    main()