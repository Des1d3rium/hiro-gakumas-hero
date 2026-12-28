package start

// 开局页「使用双倍券」（12-04 用户）：開始確認页「獲得量上昇アイテム」两项（ノート数 / 支援強化Pt）勾不勾「使う」。
// 原来程序写死「不勾」，玩家事先勾上的也被点掉。发起新的一局时总是带 --boost on / off；缺省不勾（12-06 用户：不消耗券）。
// 默认值在设置页「开局默认」，开局页只改这一局（examsearch.go）。

// boostFinalsNote 是本战阶段勾了双倍券时的提示：选拔后保留的本战走「H.I.F本戦へ」开始页，--boost 在那里不生效（opening.prepare 只记 warning）。
const boostFinalsNote = "单独开始本战时不生效"

// useBoost 是现在选的「使用双倍券」（没选过按缺省：不用）。
func (ss *searchState) useBoost() bool {
	return flag(ss.cur.Boost, ss.prefs.Boost)
}

// boostLabel 是「再打一把」选项上写的这一局用不用券。
func (ss *searchState) boostLabel() string {
	if ss.useBoost() {
		return "使用双倍券"
	}
	return "不使用双倍券"
}

// boostArgs 是 --boost 参数。
func (ss *searchState) boostArgs() []string {
	if ss.useBoost() {
		return []string{"--boost", "on"}
	}
	return []string{"--boost", "off"}
}

// boostRow 是确认卡上「双倍券」那一行；H.I.F 本战（mode=main）写明开始页不应用。没带 --boost 时 ok=false。
func boostRow(kind string, flags map[string]string) ([2]string, bool) {
	switch flags["boost"] {
	case "on":
		if kind == "hif" && flags["mode"] == "main" {
			return [2]string{"双倍券", "使用（" + boostFinalsNote + "）"}, true
		}
		return [2]string{"双倍券", "使用"}, true
	case "off":
		return [2]string{"双倍券", "不使用"}, true
	}
	return [2]string{}, false
}

// withBoost 是带上现在「使用双倍券」选择的一份参数（首页「再打一把」按上次参数重开时用：旧记录没有 boost）。
func (ss *searchState) withBoost(params map[string]any) map[string]any {
	out := make(map[string]any, len(params)+1)
	for k, v := range params {
		out[k] = v
	}
	out["boost"] = ss.boostArgs()[1]
	return out
}
