package start

// 开局页「活动模式」（12-10）：H.I.F 页「イベントモード」开关。原来程序不碰这个开关，活动模式只能在游戏里手动开局再「接着」接管。
// 12-14 用户：初 / N.I.A 活动期间也能打活动模式（开关在剧本页），三个模式共用这一个选择。
// H.I.F / 初 / N.I.A 新开一局时总是带 --event on / off：勾上 = 活动模式，不勾 = 普通模式（程序把开关切到对应位置；这一期没有开关时
// 普通模式照常开、活动模式停下不开局）。初 / N.I.A 剧本页的开关和 H.I.F 页同一位置、同一样式（12-14 实机）。默认值在设置页「开局默认」，开局页只改这一局（examsearch.go）。

// eventFinalsNote 是本战勾了活动模式时的提示：活动模式本战只能用活动模式下打出的选拔回忆（没有时游戏里「本戦」按钮是灰的）。
const eventFinalsNote = "仅可使用活动模式下获得的选拔回忆"

// eventFollowNote：本战开局时画面已经停在开始确认页（选拔后直接进本战）不经过 H.I.F 页，开关不生效，活动模式跟着选拔那一局。
const eventFollowNote = "选拔后继续本战时，以选拔时的模式为准"

// eventMissingNote 是开了活动模式时的提示。
const eventMissingNote = "游戏内无活动模式开关时，将无法开局"

// eventLabel 是开局页上的选项名。
const eventLabel = "活动模式"

// eventKind：开局页有「活动模式」这一行、新开时带 --event 的任务种类。
func eventKind(kind string) bool {
	return kind == "hif" || kind == "hajime" || kind == "nia"
}

// useEvent 是现在选的「活动模式」（没选过 = 普通模式）。
func (ss *searchState) useEvent() bool {
	return flag(ss.cur.Event, ss.prefs.Event)
}

// eventArgsFor 是 kind 的 --event 参数：H.I.F / 初 / N.I.A 总带 on / off，别的任务不带。
func (ss *searchState) eventArgsFor(kind string) []string {
	if !eventKind(kind) {
		return nil
	}
	return ss.eventArgs()
}

// eventArgs 是 --event 参数。
func (ss *searchState) eventArgs() []string {
	if ss.useEvent() {
		return []string{"--event", "on"}
	}
	return []string{"--event", "off"}
}

// eventRow 是确认卡上「模式」那一行（H.I.F / 初 / N.I.A 新开一局）。没带 --event 时 ok=false。
func eventRow(kind string, flags map[string]string) ([2]string, bool) {
	if !eventKind(kind) || flags["command"] == "resume" {
		return [2]string{}, false
	}
	main := kind == "hif" && flags["mode"] == "main"
	switch flags["event"] {
	case "on":
		if main {
			return [2]string{"模式", "活动模式（" + eventFinalsNote + "；" + eventFollowNote + "）"}, true
		}
		return [2]string{"模式", "活动模式"}, true
	case "off":
		if main {
			return [2]string{"模式", "普通模式（" + eventFollowNote + "）"}, true
		}
		return [2]string{"模式", "普通模式"}, true
	}
	return [2]string{}, false
}

// withEvent 是带上现在「活动模式」选择的一份 kind 参数（首页「再打一把」按上次参数重开时用：旧记录没有 event）。
// 规则同 eventArgsFor。
func (ss *searchState) withEvent(kind string, params map[string]any) map[string]any {
	out := make(map[string]any, len(params)+1)
	for k, v := range params {
		out[k] = v
	}
	delete(out, "event")
	if a := ss.eventArgsFor(kind); a != nil {
		out["event"] = a[1]
	}
	return out
}
