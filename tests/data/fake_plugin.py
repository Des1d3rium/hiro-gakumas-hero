"""测试用的外部策略插件：stdin / stdout 一行一条 JSON-RPC 2.0（tests/test_plugins_external.py）。

方法：initialize、echo（原样回 params）、env（回环境变量名）、sleep（睡 params.s 秒再回）、die（直接退出）、
exam.decide（按环境变量 FAKE_MODE：缺省回最后一个合法动作的下标；null / oob（越界）/ hidden（带 hidden）/ sleep）、
produce.decide（回 params.kw.reply）、source.read（回一份 {t, fields, hidden}；FAKE_MODE=null 回 null）、
exam.executed 等通知记进 FAKE_NOTES 指的文件、shutdown（回 null 后退出）；其余方法回 null。
argv[1] 给了文件路径时，启动时往里追加一行（数启动次数）。
"""

import json
import os
import sys
import time

if len(sys.argv) > 1:
    with open(sys.argv[1], "a", encoding="utf-8") as f:
        f.write("start\n")

for line in sys.stdin:
    msg = json.loads(line)
    method, params, mid = msg.get("method"), msg.get("params") or {}, msg.get("id")
    result = None
    if method == "initialize":
        result = {"ok": True, "notify": ["exam.executed"]}
    elif method == "echo":
        result = params
    elif method == "env":
        result = sorted(os.environ)
    elif method == "sleep":
        time.sleep(float(params.get("s", 5)))
        result = "woke"
    elif method == "die":
        sys.exit(3)
    elif method == "exam.decide":
        mode = os.environ.get("FAKE_MODE", "")
        n = len(params.get("legal") or [])
        if mode == "null":
            result = None
        elif mode == "oob":
            result = {"pick": n + 5}
        elif mode == "sleep":
            time.sleep(10)
        elif mode == "hidden":
            result = {"pick": 0, "reason": "看了种子", "hidden": {"seed": 7}}
        else:
            result = {"pick": n - 1, "reason": "选最后一个"}
    elif method == "produce.decide":
        result = (params.get("kw") or {}).get("reply")
    elif method == "source.read":
        if os.environ.get("FAKE_MODE") != "null":
            result = {
                "t": params.get("frame_t"),
                "fields": {"score": 1234},
                "meta": {},
                "hidden": {"deck_order": ["a"]},
            }
    elif mid is None and os.environ.get("FAKE_NOTES"):
        with open(os.environ["FAKE_NOTES"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"method": method, "params": params}) + "\n")
    elif method == "shutdown":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": None}), flush=True)
        break
    if mid is not None:
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}), flush=True)
