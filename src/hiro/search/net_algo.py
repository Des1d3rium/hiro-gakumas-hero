"""H.I.F 选拔考试用大薯ki 搜索出牌（hiro.search.net_search）。

编成、开局、按画面对齐、对账护栏都沿用 ExamGnrpa，只换「这一步怎么搜」。搜索出错时抛异常，中转层这一步改用薯ki。"""

from __future__ import annotations

from hiro.search import net_search
from hiro.search.exam_algo import ExamGnrpa


class ExamNetSearch(ExamGnrpa):
    name = "hiro-exam-net"
    title = f"{net_search.TITLE}（薯ki + 同牌序比较）"

    prepare = staticmethod(net_search.prepare)

    def begin(self, ctx):
        super().begin(ctx)
        self.fired = net_search.fired_at_start(
            self.lo.get("produce_item_ids"), self.lo.get("start_enchant_ids"), self.lo.get("skills") or ()
        )

    def _search(self, ctx, free, secs):
        obs = ctx.obs
        r = net_search.shared_search().decide(
            self.rx,
            free,
            obs["exam"],
            seed=str(self.lo.get("round")),
            allowed={tuple(a) for a in obs.get("legal") or []},
            fired=self.fired,
            played=obs.get("played") or [],
        )
        meta = {"note": r["note"], "net": list(r["net"]), "cut": r["cut"], "worlds": r["worlds"]}
        if r["votes"]:
            meta["score_quantiles"] = {"50%": int(r["votes"][0][2])}
        return {"best": r["best"], "votes": r["votes"], "meta": meta}
