"""运行报告的每轮得分：考试画面最后一帧是打出最后一张牌之前的分数（GKMS 第五局 458,946 实为 629,767），有本战结果页就用结果页。"""

from hiro.contracts.game_state import ExamSession, GameState, PageState
from hiro.contracts.observation import Observation, PageObs
from hiro.contracts.trace import Step
from hiro.loop.report import summarize


def _exam(seq, label, score):
    st = GameState(
        page=PageState(name="HIF_EXAM"), exam={"score": score}, exam_session=ExamSession(label=label, turn=1)
    )
    return Step(seq=seq, t=0.0, observation=Observation(seq=seq, t=0.0, page=PageObs(name="HIF_EXAM")), state=st)


def _result(seq, fields):
    st = GameState(page=PageState(name="HIF_FINALS_RANKING"))
    return Step(
        seq=seq,
        t=0.0,
        observation=Observation(seq=seq, t=0.0, page=PageObs(name="HIF_FINALS_RANKING"), fields=fields),
        state=st,
    )


def test_round_score_from_result_page_last_attempt():
    steps = [
        _exam(1, "r1", 372038),
        _result(2, {"kind": "round_result", "round_result": 1, "finals_round": 1, "round_score": 526566}),
        _exam(3, "r2", 300000),
        _result(4, {"kind": "final", "finals_round": 2, "round_score": 419510}),  # 第一次挑战
        _exam(5, "r2", 405413),
        _result(6, {"kind": "final", "finals_round": 2, "round_score": 584964}),  # 再挑戦后采用的这次
    ]
    ex = summarize(steps)["exams"]
    assert ex["r1"]["score"] == 526566 and ex["r2"]["score"] == 584964


def test_without_result_page_keeps_exam_score():
    ex = summarize([_exam(1, "r1", 372038)])["exams"]
    assert ex["r1"]["score"] == 372038


def _after_exam(seq, before_fields, page="ACTION_SELECT"):
    """初 / N.I.A：结算名次页由考试循环 observe，记在下一步的 observations_before 里（#442 起最終的补写成不带决策的一步）。"""
    st = GameState(page=PageState(name=page))
    res = Observation(seq=seq, t=0.0, page=PageObs(name="HIF_EXAM_RESULT"), fields=before_fields)
    return Step(seq=seq + 1, t=0.0, observation=Observation(seq=seq + 1, t=0.0, page=PageObs(name=page)), state=st,
                observations_before=[res])  # fmt: skip


def _flush(seq, fields):
    st = GameState(page=PageState(name="HIF_EXAM_RESULT"))
    return Step(seq=seq, t=0.0, observation=Observation(seq=seq, t=0.0, page=PageObs(name="HIF_EXAM_RESULT"), fields=fields),
                state=st)  # fmt: skip


def test_hajime_scores_from_result_page():
    """#444（N266 续）：初的中間 / 最終分用结算名次页（日志 24,619 Pt，最后一帧 21,019）；再挑戦取最后一次；排名总表不算。"""
    steps = [
        _exam(1, "hajime-mid1", 1500),
        _after_exam(2, {"score": 1700, "rank": 1}),
        _exam(4, "hajime-final", 18000),
        _after_exam(5, {"score": 20000, "rank": 4}),  # 第一次挑战没过
        _exam(7, "hajime-final", 21019),
        _after_exam(8, {"kind": "standings", "score": 1}),  # 排名总表：不是这场的分
        _flush(10, {"score": 24619, "rank": 1}),  # 最終之后没有下一步：#442 补写的一步
    ]
    ex = summarize(steps)["exams"]
    assert ex["hajime-mid1"]["score"] == 1700 and ex["hajime-final"]["score"] == 24619
