package start

import (
	"strings"

	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
)

// 开局页「本局设置」（12-27 用户：默认值在设置页「开局默认」里，开局页改的只在这一局生效）：
// 双倍券、活动模式、继续本战、难度，和每场考试用哪种算法。发起时总是带 --exam-search（用搜索的场次，逗号分隔；都不用写 none），
// 工具层按家族变成 HIRO_EXAM_SEARCH_*。

// examGroups 是这个模式（H.I.F 再按选拔 / 本战）对应的场次组；没有考试选择的模式返回空。
// H.I.F「继续培育」不知道进行中的是选拔还是本战（页签可能停在另一个），两组都带上（只带一组时，另一组会被工具层写成全不搜索）。
func examGroups(mode string, hifMain int, both bool) []string {
	switch mode {
	case "hajime", "nia":
		return []string{mode}
	case "hif":
		if both {
			return []string{"hif-q", "hif-m"}
		}
		return []string{[]string{"hif-q", "hif-m"}[min(max(hifMain, 0), 1)]}
	}
	return nil
}

// searchState 是这一局的设置：默认值，加上只在这一局改的。
type searchState struct {
	home     string
	formSets map[string]formSet
	times    map[string]int
	prefs    common.StartPrefs // 默认值（设置页写，这里不写回）
	cur      common.StartPrefs // 这一局改过、和默认不同的
}

func (ss *searchState) load(h plugin.Host) {
	ss.home = h.Home()
	ss.prefs = common.LoadStartPrefs(ss.home)
	ss.formSets, ss.times = ss.prefs.FormationSets, ss.prefs.Times
}

func (ss *searchState) save() {
	p := common.LoadStartPrefs(ss.home)
	p.FormationSets, p.Times = ss.formSets, ss.times
	_ = common.SaveStartPrefs(ss.home, p)
}

// defaults 是只按默认值的一份（首页「再打一把」：不受开局页这一局改动的影响）。
func (ss *searchState) defaults() *searchState { return &searchState{prefs: ss.prefs} }

// flag 是一个开关现在的值：这一局改过用改的，没改用默认。
func flag(cur, def *bool) bool {
	if cur != nil {
		return *cur
	}
	return common.On(def)
}

// setFlag 改这一局的开关；改回和默认一样就算没改。
func setFlag(cur **bool, def *bool, v bool) {
	*cur = nil
	if v != flag(nil, def) {
		*cur = &v
	}
}

// changed 是这一局改过、而且现在和默认不同（默认值后来在设置页改成一样的不算）。
func changed(cur, def *bool) bool { return cur != nil && *cur != flag(nil, def) }

// on 是这一场用不用搜索。
func (ss *searchState) on(group string, r common.ExamRound) bool {
	if v, ok := ss.cur.ExamSearch[group][r.Key]; ok {
		return v
	}
	return ss.prefs.Search(group, r)
}

func (ss *searchState) set(group, key string, v bool) { ss.cur = ss.cur.WithSearch(group, key, v) }

// difficulty 是初 / N.I.A 的难度（别的模式为空）。
func (ss *searchState) difficulty(kind string) string {
	switch kind {
	case "hajime":
		return or(ss.cur.HajimeDiff, or(ss.prefs.HajimeDiff, defaultDiff(kind)))
	case "nia":
		return or(ss.cur.NiaDiff, or(ss.prefs.NiaDiff, defaultDiff(kind)))
	}
	return ""
}

func (ss *searchState) setDifficulty(kind, v string) {
	switch kind {
	case "hajime":
		ss.cur.HajimeDiff = v
	case "nia":
		ss.cur.NiaDiff = v
	}
}

// args 是 --exam-search 参数（这个模式没有考试选择时为空）。
func (ss *searchState) args(groups []string) []string {
	if len(groups) == 0 {
		return nil
	}
	var on []string
	for _, group := range groups {
		for _, r := range common.ExamRounds[group] {
			if ss.on(group, r) {
				on = append(on, r.Key)
			}
		}
	}
	if len(on) == 0 {
		return []string{"--exam-search", "none"}
	}
	return []string{"--exam-search", strings.Join(on, ",")}
}

// examText 是考试出牌的一句话，写实际用的算法：都一样时只写算法名，不一样时写「薯ki，最终考试使用 大薯ki」；
// 独立考试引擎接管时写引擎，练习课另写。
func examText(kind string, groups []string, on func(group string, r common.ExamRound) bool) string {
	cfg := common.Exam()
	fast, search := cfg.Algos(kind)
	engine := false
	var searched, all []string
	for _, group := range groups {
		for _, r := range common.ExamRounds[group] {
			if cfg.Takes(r.Key) {
				engine = true
				continue
			}
			all = append(all, r.Name)
			if on(group, r) {
				searched = append(searched, r.Name)
			}
		}
	}
	text := ""
	switch {
	case len(all) == 0:
	case len(searched) == 0:
		text = fast
	case len(searched) == len(all):
		text = search
	default:
		text = fast + "，" + strings.Join(searched, "、") + "使用 " + search
	}
	switch {
	case engine && text != "":
		return common.EngineName + "；" + strings.Join(all, "、") + "：" + text
	case engine:
		return common.EngineName
	}
	return text
}

// examSearchRow 是确认卡上「考试出牌」那一行。没带 --exam-search 时 ok=false。
func examSearchRow(kind string, flags map[string]string) ([2]string, bool) {
	v, has := flags["exam-search"]
	if !has {
		return [2]string{}, false
	}
	hifMain := 0
	if flags["mode"] == "main" {
		hifMain = 1
	}
	groups := examGroups(kind, hifMain, flags["command"] == "resume" || flags["then-main"] == "true")
	if len(groups) == 0 {
		return [2]string{}, false
	}
	on := map[string]bool{}
	for _, k := range strings.Split(v, ",") {
		on[strings.TrimSpace(k)] = true
	}
	return [2]string{"考试出牌", examText(kind, groups, func(_ string, r common.ExamRound) bool { return on[r.Key] })}, true
}
