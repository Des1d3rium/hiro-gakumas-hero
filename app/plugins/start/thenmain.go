package start

// 开局页「选拔通过后继续本战」（12-16 用户）：H.I.F 选拔新开一局时可勾。勾上发 --then-main：选拔任务正常结束后，
// 服务另开一个本战任务（--chained，从结算停下的「H.I.F本戦へ」开始页开，回忆用刚打出的那份；不在那页 = 选拔没过等，写成结果、不开）。默认值在设置页「开局默认」，开局页只改这一局（examsearch.go）。

// thenMainLabel 是开局页上的选项名。
const thenMainLabel = "选拔通过后继续本战"

// useThenMain 是现在选的「接着打本战」（没选过 = 不接）。
func (ss *searchState) useThenMain() bool {
	return flag(ss.cur.ThenMain, ss.prefs.ThenMain)
}

// thenMainArgs 是 --then-main 参数（不接时为空）。
func (ss *searchState) thenMainArgs() []string {
	if ss.useThenMain() {
		return []string{"--then-main"}
	}
	return nil
}

// withThenMain 是按现在「选拔通过后继续本战」选择改过的一份参数（首页「再打一把」：不照抄上次任务的，跟双倍券 / 活动模式一样按现在的）。
// 只管选拔（再打一把总是新开一局，接着打的记录也一样）；本战的记录去掉这一项。
func (ss *searchState) withThenMain(params map[string]any) map[string]any {
	out := make(map[string]any, len(params)+1)
	for k, v := range params {
		out[k] = v
	}
	delete(out, "then_main")
	if mode, _ := out["mode"].(string); (mode == "" || mode == "qualify") && ss.useThenMain() {
		out["then_main"] = true
	}
	return out
}

// thenMainRow 是确认卡上「之后」那一行（H.I.F 选拔带了 --then-main）。
func thenMainRow(kind string, flags map[string]string) ([2]string, bool) {
	if kind != "hif" || flags["mode"] == "main" || flags["then-main"] != "true" {
		return [2]string{}, false
	}
	return [2]string{"之后", "继续本战（使用本次获得的选拔回忆）"}, true
}
