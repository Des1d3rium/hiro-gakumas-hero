"""测试用的外部策略插件：stdin / stdout 一行一条 JSON-RPC 2.0（tests/test_plugins_external.py）。

方法：initialize、echo（原样回 params）、env（回环境变量名）、sleep（睡 params.s 秒再回）、die（直接退出）、
exam.decide（回 {"pick": params.legal 的个数 - 1}）、shutdown（回 null 后退出）。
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
        result = {"pick": len(params.get("legal") or []) - 1}
    elif method == "shutdown":
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": None}), flush=True)
        break
    if mid is not None:
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}), flush=True)
