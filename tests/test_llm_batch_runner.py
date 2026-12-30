"""Unit and local mock-HTTP stress tests for Layer-3 single-paper isolated (`batch_size=1`) API batch runner."""

from __future__ import annotations

import http.server
import importlib.util
import io
import json
import re
import socketserver
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(REPO_ROOT / "packages"), str(REPO_ROOT / "skills" / "evidence-lit-review" / "scripts"), str(REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import atomic_write_csv, atomic_write_json, atomic_write_text  # noqa: E402
from evidence_core.bus_schema import CSV_SCHEMAS  # noqa: E402
from evidence_core.llm_batch_runner import resolve_provider, run_api_batches  # noqa: E402


def _load_plan_batches():
    spec = importlib.util.spec_from_file_location(
        "plan_extract_batches_isolated",
        REPO_ROOT / "skills" / "evidence-lit-review" / "scripts" / "plan_extract_batches.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


plan_extract_batches = _load_plan_batches()


class _ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def _seed_mini_project(root: Path, n_papers: int = 4) -> Path:
    proj = root / "mini_proj"
    (proj / "_fulltext_cache").mkdir(parents=True, exist_ok=True)
    atomic_write_json(proj / "metadata.json", {"schema_version": "3.0", "topic": "Mock API Runner Test"})
    sc_rows = []
    for i in range(1, n_papers + 1):
        rid = f"R{i:02d}"
        acc = f"{81.0 + i:.2f}%"
        row = {c: "" for c in CSV_SCHEMAS["screening.csv"]}
        row.update(
            {
                "record_id": rid,
                "study_id": f"S{i:02d}",
                "title": f"Mock Paper {i}",
                "authors": f"Jane Doe{i}",
                "year": "2025",
                "venue": "NeurIPS",
                "document_type": "conference",
                "full_text_status": "full_text",
                "pass_a_decision": "keep",
                "pass_b_decision": "keep",
                "final_decision": "keep",
            }
        )
        sc_rows.append(row)
        md = f"# {rid}\n\n- **source_mode**: `arxiv_html`\n\n## Section Excerpts\n\n### 4.1 Results\n\nAccuracy reaches {acc} in Table 1.\n"
        atomic_write_text(proj / "_fulltext_cache" / f"{rid}.full.md", md)
        atomic_write_text(proj / "_fulltext_cache" / f"{rid}.md", md)

    atomic_write_csv(proj / "screening.csv", CSV_SCHEMAS["screening.csv"], sc_rows)
    atomic_write_csv(proj / "evidence_table.csv", CSV_SCHEMAS["evidence_table.csv"], [])
    atomic_write_csv(proj / "reference_map.csv", CSV_SCHEMAS["reference_map.csv"], [])
    atomic_write_csv(proj / "evidence_matrix_by_route.csv", CSV_SCHEMAS["evidence_matrix_by_route.csv"], [])
    plan_extract_batches.plan_batches(proj, batch_size=2, routes_arg="route-a,route-b")
    return proj


def _valid_row_payload(rid: str, metric: str) -> dict[str, str]:
    return {
        "record_id": rid,
        "ref_no": "[1]",
        "cite_key": f"Doe2025_{rid}",
        "technical_route": "route-a",
        "research_question": f"Test question for {rid}.",
        "study_type": "empirical",
        "datasets": "Bench-X",
        "method": f"Method description for {rid}.",
        "comparators": "ERM baseline",
        "outcomes": f"Achieves {metric} accuracy in Table 1.",
        "key_findings": f"{rid} reaches {metric} under zero-target evaluation.",
        "limitations": "Evaluated on single benchmark.",
        "review_relevance": "Primary test anchor",
        "evidence_strength": "strong",
        "evidence_direction": "supportive",
        "evidence_checked": "Sec. 4.1, Table 1",
        "evidence_locator": "Sec. 4.1, Table 1",
        "methodological_quality": "high",
        "quality_flags": "verified",
        "comparison_validity": "comparable",
        "citable_claim": f"{rid} achieves {metric} accuracy on Bench-X (Table 1).",
    }


class Layer3BatchRunnerTests(unittest.TestCase):
    def test_provider_auto_resolution_and_dry_run_cost_and_max_papers_cap(self) -> None:
        self.assertEqual(resolve_provider("auto", model="gemini-2.5-pro", base_url=""), "gemini")
        self.assertEqual(resolve_provider("auto", model="claude-3-7-sonnet", base_url=""), "anthropic")
        self.assertEqual(resolve_provider("auto", model="deepseek-chat", base_url="https://api.deepseek.com/v1"), "openai")

        with tempfile.TemporaryDirectory(prefix="l3_dry_") as tmpdir:
            proj = _seed_mini_project(Path(tmpdir), n_papers=4)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = plan_extract_batches.main([str(proj), "--run-api", "--dry-run-cost", "--model", "mock-v1"])
            self.assertEqual(rc, 0)
            rep = json.loads(buf.getvalue())
            self.assertEqual(rep["batch_size_enforced"], 1)
            self.assertEqual(rep["pending_api_calls"], 4)
            self.assertGreater(rep["estimated_prompt_tokens"], 100)

            # --max-papers circuit breaker blocks before any HTTP call
            rc_cap, cap_rep = run_api_batches(
                proj, provider="openai", model="mock-v1", base_url="http://127.0.0.1:9/v1", max_papers=2
            )
            self.assertEqual(rc_cap, 1)
            self.assertEqual(cap_rep["status"], "blocked_max_papers")

    def test_gemini_and_anthropic_wire_adapters_and_persistent_hallucination_quarantine(self) -> None:
        class TriProtocolHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8"))
                if ":generateContent" in self.path:
                    u_txt = body["contents"][0]["parts"][0]["text"]
                    rid = re.search(r"\bR\d{2}\b", u_txt).group(0)
                    acc = f"{81.0 + int(rid[1:]):.2f}%"
                    resp = {
                        "candidates": [{"content": {"parts": [{"text": json.dumps(_valid_row_payload(rid, acc))}]}}],
                        "usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 120, "cachedContentTokenCount": 200},
                    }
                elif self.path.endswith("/messages"):
                    u_txt = body["messages"][0]["content"]
                    rid = re.search(r"\bR\d{2}\b", u_txt).group(0)
                    # Always emit fabricated 99.77% on R02 even on repair retry -> must be quarantined!
                    acc = "99.77%" if rid == "R02" else f"{81.0 + int(rid[1:]):.2f}%"
                    resp = {
                        "content": [{"type": "text", "text": json.dumps(_valid_row_payload(rid, acc))}],
                        "usage": {"input_tokens": 310, "output_tokens": 115, "cache_read_input_tokens": 180},
                    }
                else:
                    resp = {}
                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

        server = _ThreadedHTTPServer(("127.0.0.1", 0), TriProtocolHandler)
        port = server.server_address[1]
        srv_t = threading.Thread(target=server.serve_forever, daemon=True)
        srv_t.start()
        try:
            with tempfile.TemporaryDirectory(prefix="l3_tri_") as tmpdir:
                # 1. Gemini native wire format succeeds cleanly
                proj_g = _seed_mini_project(Path(tmpdir) / "g", n_papers=2)
                rc_g, rep_g = run_api_batches(
                    proj_g,
                    provider="gemini",
                    model="gemini-2.5-flash",
                    base_url=f"http://127.0.0.1:{port}/v1beta",
                    concurrency=2,
                    strict_enums=True,
                )
                self.assertEqual(rc_g, 0, json.dumps(rep_g))
                self.assertEqual(rep_g["summary"]["verified_papers"], 2)
                self.assertEqual(rep_g["summary"]["provider_cached_tokens"], 400)

                # 2. Anthropic native wire format quarantines persistent R02 hallucination & fails closed under strict_enums
                proj_a = _seed_mini_project(Path(tmpdir) / "a", n_papers=2)
                rc_a, rep_a = run_api_batches(
                    proj_a,
                    provider="anthropic",
                    model="claude-3-7-sonnet",
                    base_url=f"http://127.0.0.1:{port}/v1",
                    concurrency=2,
                    strict_enums=True,
                )
                self.assertEqual(rc_a, 1)
                self.assertEqual(rep_a["summary"]["verified_papers"], 1)
                self.assertEqual(rep_a["summary"]["needs_human_review"], 1)
                self.assertEqual(rep_a["quarantined_records"][0]["record_id"], "R02")
        finally:
            server.shutdown()
            server.server_close()
            srv_t.join(timeout=2.0)

    def test_nextgen_openai_model_omits_temperature_and_normalizes_enum_case(self) -> None:
        seen_payloads: list[dict[str, object]] = []

        class NextGenHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8"))
                seen_payloads.append(body)
                if "temperature" in body:
                    err = b'{"error":{"message":"Unsupported value: temperature does not support 0.0 with this model"}}'
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(err)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(err)
                    return
                u_txt = body["messages"][-1]["content"]
                rid = re.search(r"\bR\d{2}\b", u_txt).group(0)
                acc = f"{81.0 + int(rid[1:]):.2f}%"
                row = _valid_row_payload(rid, acc)
                row["evidence_strength"] = "Strong"
                row["methodological_quality"] = "High"
                row["evidence_direction"] = "Supportive"
                row["comparison_validity"] = "Comparable"
                resp = {
                    "choices": [{"message": {"content": json.dumps(row)}}],
                    "usage": {"prompt_tokens": 200, "completion_tokens": 100},
                }
                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

        server = _ThreadedHTTPServer(("127.0.0.1", 0), NextGenHandler)
        port = server.server_address[1]
        srv_t = threading.Thread(target=server.serve_forever, daemon=True)
        srv_t.start()
        try:
            with tempfile.TemporaryDirectory(prefix="l3_ng_") as tmpdir:
                proj = _seed_mini_project(Path(tmpdir), n_papers=2)
                rc, rep = run_api_batches(
                    proj,
                    provider="openai",
                    model="gpt-6.3-astra",
                    base_url=f"http://127.0.0.1:{port}/v1",
                    concurrency=2,
                    reasoning_effort="high",
                    strict_enums=True,
                )
                self.assertEqual(rc, 0, json.dumps(rep))
                self.assertEqual(rep["summary"]["verified_papers"], 2)
                self.assertEqual(rep["summary"]["self_repair_retries_triggered"], 0)
                self.assertTrue(all("temperature" not in p for p in seen_payloads))
                self.assertTrue(all(p.get("reasoning_effort") == "high" for p in seen_payloads))

                # Also verify automatic HTTP 400 temperature fallback for custom model names
                seen_payloads.clear()
                proj2 = _seed_mini_project(Path(tmpdir) / "fb", n_papers=1)
                rc2, rep2 = run_api_batches(
                    proj2,
                    provider="openai",
                    model="custom-reasoning-x",
                    base_url=f"http://127.0.0.1:{port}/v1",
                    concurrency=1,
                    strict_enums=True,
                )
                self.assertEqual(rc2, 0, json.dumps(rep2))
                self.assertEqual(len(seen_payloads), 2)
                self.assertIn("temperature", seen_payloads[0])
                self.assertNotIn("temperature", seen_payloads[1])
        finally:
            server.shutdown()
            server.server_close()
            srv_t.join(timeout=2.0)

    def test_100_paper_crash_resume_rate_limit_and_self_repair_benchmark(self) -> None:
        import run_benchmark  # noqa: E402

        res = run_benchmark.run_batch_api_stress_benchmark(100)
        self.assertEqual(res["status"], "pass", json.dumps(res))
        self.assertFalse(res["multi_paper_context_leak"])
        self.assertEqual(res["pass1_verified_before_crash"], 46)
        self.assertEqual(res["pass2_sqlite_cache_hits"], 46)
        self.assertEqual(res["duplicate_http_calls_for_cached_papers"], 0)
        self.assertEqual(res["final_merged_rows"], 100)


if __name__ == "__main__":
    unittest.main()
