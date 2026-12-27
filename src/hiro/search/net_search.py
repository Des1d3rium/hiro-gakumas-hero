"""H.I.F 出牌搜索「大薯ki」：薯ki 提候选，几个候选在同一批「可能的世界」里由薯ki打到终局，比谁平均赚得多。

算法同公开模型仓库 bjan1234/shuki-gakumas-model 的 search/daishuki.py（同一作者），引擎换成我们的 gakumas_exam_rs：
1. 薯ki看引擎局面给合法动作打分；语义相同的动作只留一个。概率 ≥ P_MIN 的前 TOP_K 个当候选，薯ki首选一定在内；
2. 重抽若干个世界（山札顺序、之后的随机数、还没公开的回合属性），所有候选用同一批；
3. 每个候选在每个世界里先打这一手，之后由薯ki按首选打到终局，取终局 log 分；
4. 分几轮加世界，和薯ki首选逐世界相减，明显更差的候选提前淘汰；最好的候选平均多赚 > Z × 标准误才推翻薯ki。

不偷看：引擎局面交出去之前先把山札按卡面排好、随机数清掉（canonical），结果和引擎里的山札顺序无关。
快：一个世界一份活，分给几个常驻进程（每个进程一份模型、单线程）。到时限就停，没打完的那轮整轮作废，用前面完整的轮决定；
第一轮都没打完就听薯ki的。进程出错抛 NetSearchError，由调用方退回薯ki。

开关 HIRO_HIF_SEARCH=net（缺省 gnrpa = 原来的 Rust GNRPA）。只管 H.I.F 里选了「搜索」的场次。
"""

from __future__ import annotations

import json
import logging
import math
import multiprocessing
import os
import random
import threading
import time
from concurrent.futures import FIRST_EXCEPTION, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from typing import Any

logger = logging.getLogger("hiro.search.net")

ENV = "HIRO_HIF_SEARCH"
TITLE = "大薯ki"
ROUNDS = (8, 8, 16)  # 每轮新加几个世界
TOP_K = 4
P_MIN = 0.03
Z = 1.5  # 推翻薯ki要求的把握
DROP_Z = 1.5  # 平均差 < −DROP_Z × 标准误：提前淘汰
SECONDS = 15.0  # 一步最多这么久（含等进程准备好）
MAX_DECISIONS = 300
MAX_WORKERS = 8


class NetSearchError(RuntimeError):
    """这一步搜不了（进程没起来 / 出错）。"""


def selected() -> bool:
    """设置里选了大薯ki没有。"""
    v = (os.environ.get(ENV) or "").strip().lower()
    if v not in ("", "gnrpa", "net", "0", "off"):
        logger.warning("%s=%r 不认识（gnrpa / net），按 gnrpa", ENV, v)
    return v == "net"


def wanted() -> bool:
    """H.I.F 的搜索要不要用大薯ki：选了，并且薯ki能用（没关 UINet、没换别的模型）。"""
    from hiro.bench_bridge import hif_model

    if not selected():
        return False
    if not hif_model.wanted():
        logger.warning("%s=net 要用薯ki，但设置里关了 UINet 或换了别的模型：照旧用 GNRPA 搜索", ENV)
        return False
    return True


# ---------------------------------------------------------------- 纯逻辑


def softmax(lg: list[float]) -> list[float]:
    m = max(lg)
    e = [math.exp(x - m) for x in lg]
    s = sum(e)
    return [x / s for x in e]


def paired(d: list[float]) -> tuple[float, float]:
    """平均数和标准误。"""
    n = len(d)
    m = sum(d) / n
    return (m, math.sqrt(sum((x - m) ** 2 for x in d) / (n - 1) / n)) if n > 1 else (m, math.inf)


def action_key(obs: dict, a) -> str:
    """语义相同的动作（同卡、同强化、同定制、同成长；同一种饮料）只比一次。"""
    if a[0] == "play":
        return "p" + json.dumps({k: v for k, v in obs["hand"][a[1]].items() if k != "p"}, sort_keys=True)
    if a[0] == "drink":
        return "d" + json.dumps(obs["drinks"][a[1]])
    return json.dumps(list(a))


def candidates(obs: dict, acts: list, p: list[float], top_k: int = TOP_K, p_min: float = P_MIN) -> list[int]:
    """当候选的动作下标，第一个是薯ki首选。"""
    order = sorted(range(len(acts)), key=lambda i: -p[i])  # 并列取前面的
    seen: set = set()
    out: list[int] = []
    for i in order:
        if out and (len(out) >= top_k or p[i] < p_min):
            break
        k = action_key(obs, acts[i])
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def compare(cand: list[int], play_round, rounds=ROUNDS) -> tuple[int, dict]:
    """逐轮比较。play_round(还活着的候选, 世界编号) → [世界][候选] 的 log 分，没打完返回 None。

    → (选中的候选, {vals: 每个候选的各世界 log 分, diff: 对首选的 (平均差, 标准误), cut: 是否超时})。"""
    g = cand[0]
    vals: dict[int, list[float]] = {i: [] for i in cand}
    diff: dict[int, tuple[float, float]] = {}
    alive, done, cut = list(cand), 0, False
    for n in rounds:
        got = play_round(alive, range(done, done + n))
        if got is None:
            cut = True
            break
        done += n
        for j, i in enumerate(alive):
            vals[i] += [w[j] for w in got]
        for i in alive[1:]:
            diff[i] = paired([x - y for x, y in zip(vals[i], vals[g])])
        alive = [g] + [i for i in alive[1:] if diff[i][0] > -DROP_Z * diff[i][1]]
        if len(alive) == 1:
            break
    best = max(alive[1:], key=lambda i: diff[i][0], default=g) if done else g
    if best != g and not diff[best][0] > Z * diff[best][1]:
        best = g
    return best, {"vals": vals, "diff": diff, "cut": cut}


def canonical(rx, free: list[int]):
    """去掉引擎里的隐藏信息：山札按卡面排序、没公开的回合属性排序、随机数清掉。返回副本。"""
    w = rx.clone()
    st = json.loads(w.export_json())
    face = {c["guid"]: json.dumps({k: v for k, v in c.items() if k != "guid"}, sort_keys=True) for c in st["cards"]}
    w.set_zone("deck", sorted(w.zone("deck"), key=lambda g: (face.get(g, ""), g)))
    tt = [int(t) for t in w.turn_types]
    idx = [i for i in free if i < len(tt)]
    for i, t in zip(idx, sorted(tt[i] for i in idx)):
        tt[i] = t
    w.turn_types = tt
    w.rng_state = 1
    return w


START_PHASES = {6, 21}  # ExamStartExam；ExamTurnTimer（H.I.F 回忆的「試験開始時」）


def fired_at_start(items, enchants=(), skills=()) -> list[str]:
    """开考时发动一次就用完的附魔（H.I.F応援棒、定制 P 道具、H.I.F 回忆…）。引擎发动后就删，薯ki 训练时看到的局面里一直留着，
    要补回去。items：P 道具；enchants：开考附魔 id；skills：回忆技能 p_memory_skill-…。"""
    from hiro.sim.engine import master_commit

    from gakumas_exam.master import shared  # type: ignore[import-not-found]
    from gakumas_exam.setup import item_enchants, permanent_enchants, skill_enchants  # type: ignore[import-not-found]

    m = shared(master_commit())
    rows = []
    for item in items or ():
        try:
            rows += [x[-1] for x in (item_enchants(m, item) or (None, []))[1]] + permanent_enchants(m, item)
        except Exception as e:  # noqa: BLE001  主数据没有这一项
            logger.info("P 道具 %s 查不到附魔：%s", item, e)
    for eid in enchants or ():
        try:
            rows.append(m.enchant(eid))
        except Exception as e:  # noqa: BLE001
            logger.info("开考附魔 %s 查不到：%s", eid, e)
    for sk in skills or ():
        rows += skill_enchants(m, sk)
    out = []
    for r in rows:
        trig = m.trigger(r["produceExamTriggerId"]) or {}
        phases = set(trig.get("phaseTypes") or ())
        if phases and phases <= START_PHASES:
            out.append(r["id"])  # 同一件带了两份就是两条
    return out


# ---------------------------------------------------------------- 工作进程


class _Board:
    """一条推演：引擎局面 + 薯ki要看的、引擎没记的东西（这回合按打出时的样子记的牌）。"""

    __slots__ = ("exam", "fired", "played", "rx", "turn", "view")

    def __init__(self, rx, job: dict):
        """job：exam、fired、played（None = 按引擎记录）。"""
        self.rx, self.exam, self.fired = rx, job["exam"], job["fired"]
        self.turn, self.view = int(rx.current_turn), None
        self.played: list | None = None if job["played"] is None else list(job["played"])

    def obs(self) -> dict:
        if self.view is None:
            from hiro.bench_bridge.uiobs import from_engine

            st = json.loads(self.rx.export_json())
            o = from_engine(
                st, self.exam, self.rx.legal_actions(), customize_ids=_W.customize, played=self.played or ()
            )
            if self.played is None:
                self.played = list(o["played"])
            have = {e[0] for e in o["ench"]}
            o["ench"] = [[e, -1, -1] for e in self.fired if e not in have] + o["ench"]
            self.view = o
        return self.view

    def step(self, a) -> None:
        a = tuple(a)
        card = self.obs()["hand"][a[1]] if a[0] == "play" else None
        self.rx.step(a)
        self.rx.advance()
        self.view = None
        if int(self.rx.current_turn) != self.turn:
            self.turn, self.played = int(self.rx.current_turn), []
        elif card is not None and self.played is not None:
            self.played.append({k: v for k, v in card.items() if k != "p"})

    def ready(self) -> bool:
        """只有一个合法动作就直接走，直到真要选（True）或终局（False）。"""
        for _ in range(MAX_DECISIONS):
            if self.rx.ended:
                return False
            legal = self.rx.legal_actions()
            if len(legal) > 1:
                return True
            self.step(legal[0])
        return False


class _W:
    """工作进程里常驻的东西。"""

    policy: Any = None
    customize: Any = None
    cancel: Any = None
    rs: Any = None
    error: str = ""
    base: tuple = ("", None)  # 最近一份局面（同一步的几份活共用）


def _quiet_process() -> None:
    """低一档优先级，不抢模拟器和识别的 CPU；主进程没了就跟着退出（Windows 上进程池的子进程不会自己退）。"""
    try:
        if os.name == "nt":
            import ctypes

            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000)  # BELOW_NORMAL
        else:
            os.nice(5)
    except Exception:  # noqa: BLE001  调不了优先级不影响结果
        pass
    parent = multiprocessing.parent_process()
    if parent is not None:

        def follow():
            parent.join()
            os._exit(0)

        threading.Thread(target=follow, daemon=True).start()


def _init(model: str, master: str, cancel) -> None:
    try:
        _quiet_process()
        import hiro.sim  # noqa: F401  引擎路径
        from hiro.bench_bridge.advisor import _customize_ids

        import gakumas_exam_rs  # type: ignore[import-not-found]
        from gkms_uinet import Policy  # type: ignore[import-not-found]

        _W.rs, _W.cancel, _W.customize = gakumas_exam_rs, cancel, _customize_ids()
        _W.policy = Policy(model, master, threads=1)
    except Exception as e:  # noqa: BLE001  初始化里抛出去只会变成「进程池坏了」，看不到原因
        _W.error = f"{type(e).__name__}: {e}"


def _ping() -> str:
    time.sleep(0.05)  # 让每个进程都分到一份
    return _W.error


def _logits(boards: list[_Board]) -> list[list[float]]:
    """一批局面一起算，返回每个局面各合法动作的 logit。"""
    from hiro.bench_bridge.hif_model import batch_logits

    return batch_logits(_W.policy, [b.obs() for b in boards])


def _load(job: dict):
    if _W.error:
        raise NetSearchError(_W.error)
    if _W.base[0] != job["key"]:
        _W.base = (job["key"], _W.rs.Exam(job["master"], job["state"]))
    return _W.base[1]


def _root(job: dict) -> dict:
    """薯ki 对当前局面的看法。"""
    b = _Board(_load(job).clone(), job)
    return {"logits": _logits([b])[0], "obs": {k: b.obs()[k] for k in ("hand", "drinks", "legal")}}


def _play_world(job: dict, acts: list, seed: int) -> list[float] | None:
    """一个世界里，每个候选各打到终局 → log 分；被叫停返回 None。"""
    world = _W.rs.sample_world(_load(job), 0, job["free"], seed)
    boards = []
    for a in acts:
        b = _Board(world.clone(), job)
        b.step(a)
        boards.append(b)
    live = [b for b in boards if b.ready()]
    for _ in range(MAX_DECISIONS):
        if not live:
            break
        if _W.cancel.value >= job["token"]:
            return None
        for b, lg in zip(live, _logits(live)):
            b.step(b.obs()["legal"][max(range(len(lg)), key=lg.__getitem__)])
        live = [b for b in live if b.ready()]
    return [math.log(max(1, int(b.rx.score))) for b in boards]


# ---------------------------------------------------------------- 主进程


def worker_count() -> int:
    """工作进程数：CPU 线程数的一半，最多 8 个。"""
    return max(1, min(MAX_WORKERS, (os.cpu_count() or 2) // 2))


class NetSearch:
    def __init__(self, workers: int | None = None):
        self.workers = workers or worker_count()
        self.pool: ProcessPoolExecutor | None = None
        self.warm: list[Future] = []
        self.token = 0
        self.master = self.model = ""
        self._cancel: Any = None
        self.failed = ""  # 进程加载不了（缺依赖 / 模型坏了）：这一场不再重起

    def start(self) -> None:
        """起工作进程（后台加载模型，不等）。"""
        if self.failed:
            raise NetSearchError(f"搜索进程加载失败：{self.failed}")
        if self.pool is not None:
            return
        from hiro.bench_bridge import hif_model
        from hiro.bench_bridge.advisor import ensure_master
        from hiro.sim.engine import master_commit

        from gakumas_exam.master import shared  # type: ignore[import-not-found]
        from gakumas_exam.native import master_path  # type: ignore[import-not-found]

        self.master = master_path(shared(master_commit()))
        if not self.model:  # 核对 sha256 要约 0.3 秒，一个进程里只做一次
            self.model = str(hif_model.ensure_model(download=False))
        mp = multiprocessing.get_context("spawn")
        self._cancel = mp.Value("q", 0)
        self.token = 0
        self.pool = ProcessPoolExecutor(self.workers, mp, _init, (self.model, str(ensure_master()), self._cancel))
        self.warm = [self.pool.submit(_ping) for _ in range(self.workers)]

    def close(self) -> None:
        pool, self.pool, self.warm = self.pool, None, []
        if pool is not None:
            self._cancel.value = self.token
            pool.shutdown(wait=False, cancel_futures=True)

    def decide(
        self,
        rx,
        free: list[int],
        exam: dict,
        *,
        seed: str,
        allowed: set | None = None,
        fired: list | None = None,
        played: list | None = None,
        seconds: float = SECONDS,
        rounds: tuple = ROUNDS,
    ) -> dict:
        """rx：和画面对齐过的引擎局面；free：属性还没公开的回合下标；allowed：画面上能做的动作（没给就不限）；
        played：这回合已经打出的牌（没给就按引擎记录）；seed：场次名（回合 / 已出牌数 / 饮料数自己加上）。

        → {best, net（薯ki首选）, votes: [[动作, 世界数, 平均终局分]…]（选中的在最前）, worlds, seconds, cut, note}。"""
        t0 = time.monotonic()
        end = t0 + seconds
        base = canonical(rx, free)
        base.advance()
        legal = [tuple(a) for a in base.legal_actions()]
        if allowed is not None:
            legal = [a for a in legal if a in allowed]
        if not legal:
            raise NetSearchError("引擎局面和画面没有共同的合法动作")
        if len(legal) == 1:
            return self._result(t0, legal[0], legal[0], [], 0, False)
        try:
            self.start()
            if self.warm:
                done, late = wait(self.warm, timeout=max(0.0, end - time.monotonic()), return_when=FIRST_EXCEPTION)
                bad = next((f.result() for f in done if f.result()), "")
                if bad:
                    self.close()
                    self.failed = bad
                    raise NetSearchError(f"搜索进程加载失败：{bad}")
                if late:
                    raise NetSearchError(f"搜索进程 {seconds:.0f} 秒还没准备好")
                self.warm = []
            self.token += 1
            job = {"key": f"{id(self)}/{self.token}", "token": self.token, "master": self.master, "state": base.export_json(),
                   "free": list(free), "exam": {k: exam.get(k) for k in ("produce", "step", "plan", "idol", "crit")},
                   "fired": list(fired or []), "played": played}  # fmt: skip
            seed = f"net/{seed}/{int(base.current_turn)}/{int(base.turn_card_play_count)}/{len(base.drinks)}"
            return self._decide(job, legal, seed, t0, end, rounds)
        except BrokenProcessPool as e:
            self.close()  # 下一步重新起
            raise NetSearchError(f"搜索进程退出了（{e}）") from e

    def _decide(self, job, legal, seed, t0, end, rounds) -> dict:
        pool = self.pool
        assert pool is not None
        try:
            left = max(0.0, end - time.monotonic())
            fut = pool.submit(_root, job)
            if not wait([fut], timeout=left).done:
                raise NetSearchError("薯ki 没在时限内算完这一步")
            root = fut.result()
            lg = dict(zip(map(tuple, root["obs"]["legal"]), root["logits"]))
            p = softmax([lg[a] for a in legal])
            cand = candidates(root["obs"], legal, p)
            if len(cand) == 1:
                return self._result(t0, legal[cand[0]], legal[cand[0]], [], 0, False)
            r = random.Random(seed)
            seeds = [r.getrandbits(48) for _ in range(sum(rounds))]

            def play_round(alive, worlds):
                acts = [legal[i] for i in alive]
                futs = [pool.submit(_play_world, job, acts, seeds[w]) for w in worlds]
                done, late = wait(futs, timeout=max(0.0, end - time.monotonic()), return_when=FIRST_EXCEPTION)
                for f in done:
                    f.result()  # 出错的在这里抛
                if late:
                    for f in late:
                        f.cancel()
                    return None
                return [f.result() for f in futs]

            best, st = compare(cand, play_round, rounds)
        finally:
            self._cancel.value = self.token  # 还在跑的那几份停下，别占着下一步
        g, vals = cand[0], st["vals"]
        order = [best] + sorted((i for i in cand if i != best), key=lambda i: -(st["diff"].get(i, (0.0, 0))[0]))
        votes = [[legal[i], len(vals[i]), sum(map(math.exp, vals[i])) / max(1, len(vals[i]))] for i in order if vals[i]]
        out = self._result(t0, legal[best], legal[g], votes, len(vals[g]), st["cut"])
        if best != g:
            out["note"] += f"，改掉薯ki的首选（终局分平均多 {math.expm1(st['diff'][best][0]):+.1%}）"
        return out

    def _result(self, t0, best, net, votes, worlds, cut) -> dict:
        secs = time.monotonic() - t0
        if not votes:
            how = "时间内一轮都没比完，听薯ki的" if cut else "薯ki只看好一手，不用比"
        else:
            how = f"{worlds} 个世界、比了 {len(votes)} 手" + ("，到时限提前停" if cut else "")
        return {"best": best, "net": net, "votes": votes, "worlds": worlds, "seconds": round(secs, 2), "cut": cut,
                "note": f"{TITLE}搜索（{how}、{secs:.1f}s）"}  # fmt: skip


_shared: NetSearch | None = None


def shared_search() -> NetSearch:
    """这个进程共用的一份（选拔和本战接着用，不各起一套进程）。"""
    global _shared
    if _shared is None:
        _shared = NetSearch()
    return _shared


def prepare() -> None:
    """开考时先把搜索进程起好（后台加载）；起不来不影响开考，出牌时再报。"""
    try:
        shared_search().start()
    except Exception as e:  # noqa: BLE001
        logger.warning("%s 的搜索进程没起来：%s: %s", TITLE, type(e).__name__, e)


def close() -> None:
    """一场考完：关掉工作进程，下一场重新起。"""
    if _shared is not None:
        _shared.close()
        _shared.failed = ""
