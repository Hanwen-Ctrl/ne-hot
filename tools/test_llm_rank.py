#!/usr/bin/env python3
"""LLM 精排自检：用本地 mock 的 OpenAI 兼容接口验证打分、投票、缓存与重排。

不消耗真实额度，也不联网。运行：python tools/test_llm_rank.py
"""
import json
import os
import sys
import threading
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

CALLS = {"n": 0}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8"))
        prompt = body["messages"][0]["content"]
        payload = json.loads(prompt.split("事件：", 1)[1])
        CALLS["n"] += 1
        rows = []
        for row in payload:
            # 标题里带"储能"的给高分，用来验证重排是否真的改变了顺序
            score = 9 if "储能" in row["title"] else 4
            rows.append({"i": row["i"], "score": score, "why": "mock 打分"})
        content = json.dumps(rows, ensure_ascii=False)
        out = json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def make_event(idx, title, heat, url):
    tz = timezone(timedelta(hours=8))
    it = {"title": title, "url": url, "source": "mock", "source_id": "mock",
          "tier": "T2", "published": datetime(2026, 11, 26, 10, tzinfo=tz),
          "summary": "", "region": "global", "lang": "zh"}
    return {"title": title, "heat": heat, "rank_score": heat, "time_quality": "real",
            "category": "general", "sources": ["mock"], "known_time": True,
            "lead": it, "items": [title], "latest": it["published"]}


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["NEHOT_LLM_KEY"] = "mock-key"
    os.environ["NEHOT_LLM_BASE"] = f"http://127.0.0.1:{port}/v1"
    os.environ["NEHOT_LLM_MODEL"] = "mock"

    import nehot

    events = [
        make_event(0, "某车企发布新车配色", 9.0, "https://m/0"),
        make_event(1, "某储能企业签署 2GWh 供货协议", 6.0, "https://m/1"),
        make_event(2, "某论坛日程公布", 8.0, "https://m/2"),
    ]
    before = [e["title"] for e in events]
    out, info = nehot.llm_rank(events, top_n=30, votes=2, weight=0.6)
    after = [e["title"] for e in out]
    ok_votes = CALLS["n"] == 2, f"投票次数 {CALLS['n']}（期望 2）"
    ok_score = all("llm_score" in e for e in out), "每条候选都应有 llm_score"
    ok_order = after[0] == "某储能企业签署 2GWh 供货协议", f"重排后首位 {after[0]}"
    calls_before = CALLS["n"]
    out2, info2 = nehot.llm_rank(out, top_n=30, votes=2, weight=0.6)
    ok_cache = (CALLS["n"] == calls_before and info2["cached"] == 3), f"缓存命中 {info2['cached']} 条、调用增量 {CALLS['n'] - calls_before}"
    srv.shutdown()

    print("精排前顺序:", before)
    print("精排后顺序:", after)
    print("统计:", info)
    checks = [("投票次数", ok_votes), ("打分字段", ok_score), ("融合重排", ok_order), ("缓存复用", ok_cache)]
    bad = [n for n, (flag, _) in checks if not flag]
    for n, (flag, msg) in checks:
        print(("  [通过] " if flag else "  [失败] ") + n + "：" + msg)
    print("\n自检结果：", "全部通过" if not bad else f"失败项 {bad}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
