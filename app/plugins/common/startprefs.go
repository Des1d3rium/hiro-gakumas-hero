package common

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// 默认开局设置（HIRO_HOME/start-prefs.json）和考试出牌的算法名：设置页「开局默认」改它，开局页拿它当初始值（只在本局改，不写回），
// 首页「再打一把」按它发双倍券 / 活动模式 / 继续本战。只有界面读写这个文件；以前的文件照常能用（没有的项按缺省）。

// ExamRound 是一场能选算法的考试。
type ExamRound struct {
	Key, Name string
	Def       bool // 工具层不传参数时的缺省（初全搜、N.I.A 不搜、H.I.F 选拔不搜、本战都搜）
}

// ExamRounds 是各组的场次；组 = hajime / nia / hif-q（选拔）/ hif-m（本战）。
var ExamRounds = map[string][]ExamRound{
	"hajime": {{"mid1", "中间考试", true}, {"final", "最终考试", true}, {"lesson", "练习课", true}},
	"nia":    {{"mid1", "第 1 场试镜", false}, {"mid2", "第 2 场试镜", false}, {"final", "最终试镜", false}},
	"hif-q":  {{"q1", "选拔第 1 场", false}, {"q2", "选拔第 2 场", false}, {"q3", "选拔第 3 场", false}},
	"hif-m":  {{"r1", "本战 R1", true}, {"r2", "本战 R2", true}},
}

// Difficulties 是要选难度的模式各有哪几档；第一档是缺省。
var Difficulties = map[string][]string{
	"hajime": {"regular", "pro", "master", "legend"},
	"nia":    {"pro", "master"},
}

type FormationSet struct {
	On      bool `json:"on"`
	Support int  `json:"support,omitempty"`
	Memory  int  `json:"memory,omitempty"`
}

// StartPrefs 是 start-prefs.json。指针 / 空串 = 没存过，按缺省。
type StartPrefs struct {
	FormationSets map[string]FormationSet    `json:"formation_sets,omitempty"`
	Times         map[string]int             `json:"times,omitempty"`
	ExamSearch    map[string]map[string]bool `json:"exam_search,omitempty"` // 组 → 场次 → 用不用搜索
	Boost         *bool                      `json:"boost,omitempty"`       // 使用双倍券；缺省不用
	Event         *bool                      `json:"event,omitempty"`       // 活动模式；缺省普通模式
	ThenMain      *bool                      `json:"then_main,omitempty"`   // H.I.F 选拔通过后继续本战；缺省不接
	// 下面三项 12-27 加：打开开局页时先选哪个模式、初 / N.I.A 的难度
	Mode       string `json:"mode,omitempty"`
	HajimeDiff string `json:"hajime_difficulty,omitempty"`
	NiaDiff    string `json:"nia_difficulty,omitempty"`
}

// On 是这几个开关的值：没存过算关。
func On(p *bool) bool { return p != nil && *p }

// Search 是这一场用不用搜索（没存过按缺省）。
func (p StartPrefs) Search(group string, r ExamRound) bool {
	if v, ok := p.ExamSearch[group][r.Key]; ok {
		return v
	}
	return r.Def
}

// WithSearch 是改了这一场的一份（不动原来的 map）。
func (p StartPrefs) WithSearch(group, key string, v bool) StartPrefs {
	next := map[string]map[string]bool{}
	for g, rounds := range p.ExamSearch {
		next[g] = map[string]bool{}
		for k, x := range rounds {
			next[g][k] = x
		}
	}
	if next[group] == nil {
		next[group] = map[string]bool{}
	}
	next[group][key] = v
	p.ExamSearch = next
	return p
}

type prefsEntry struct {
	mod   time.Time
	size  int64
	prefs StartPrefs
}

var (
	prefsMu    sync.Mutex
	prefsCache = map[string]prefsEntry{}
)

func prefsPath(home string) string { return filepath.Join(home, "start-prefs.json") }

// LoadStartPrefs 读默认开局设置（每帧都能调：文件没变就用上次读到的）。读不到、内容坏了都当成没存过。
func LoadStartPrefs(home string) StartPrefs {
	if home == "" {
		return StartPrefs{}
	}
	path := prefsPath(home)
	st, err := os.Stat(path)
	if err != nil {
		return StartPrefs{}
	}
	prefsMu.Lock()
	defer prefsMu.Unlock()
	if e, ok := prefsCache[path]; ok && e.mod.Equal(st.ModTime()) && e.size == st.Size() {
		return e.prefs
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return StartPrefs{}
	}
	var p StartPrefs
	if json.Unmarshal(b, &p) != nil {
		p = StartPrefs{}
	}
	prefsCache[path] = prefsEntry{st.ModTime(), st.Size(), p}
	return p
}

// SaveStartPrefs 写默认开局设置。
func SaveStartPrefs(home string, p StartPrefs) error {
	if home == "" {
		return &plugin.UserError{Message: "数据目录未就绪"}
	}
	b, err := json.MarshalIndent(p, "", "  ")
	if err != nil {
		return err
	}
	path := prefsPath(home)
	if err := os.WriteFile(path, b, 0o644); err != nil {
		return err
	}
	prefsMu.Lock()
	delete(prefsCache, path)
	prefsMu.Unlock()
	return nil
}

// ExamConfig 是设置里影响考试出牌的三项（settings.json）。
type ExamConfig struct {
	NeuralOff bool // 关了神经网络出牌模型（exam_uinet_off）
	Engine    bool // 独立考试引擎接管（exam_engine_gakumas）
	Seedlock  bool // 引擎按种子反推（exam_engine_seedlock，还要开着审查日程，否则引擎退回普通搜索）
}

// ExamSettings 由 main 接上设置缓存（开局页、设置页每帧问，要快）；没接（测试）= 都是缺省。
var ExamSettings func() ExamConfig

// Exam 是现在的考试出牌设置。
func Exam() ExamConfig {
	if ExamSettings == nil {
		return ExamConfig{}
	}
	return ExamSettings()
}

// Takes 是这一场归不归独立考试引擎管：练习课不归（同 hiro 的 gakumas_engine 适用范围；偶像之路没有场次可选）。
func (e ExamConfig) Takes(round string) bool { return e.Engine && round != "lesson" }

// 算法名。
const (
	AlgoSoki     = "薯ki"
	AlgoBigSoki  = "大薯ki"
	AlgoUINet    = "UINet 2.2"
	AlgoGNRPA    = "GNRPA"
	AlgoRules    = "社区规则"
	EngineName   = "独立考试引擎"
	hifSearchEnv = "HIRO_HIF_SEARCH"
)

// Algos 是一种模式（hif / hajime / nia）两档实际用的算法：不搜索、搜索。
// H.I.F 的搜索看启动环境的 HIRO_HIF_SEARCH（net = 大薯ki，缺省 GNRPA；hiro.search.net_search）；大薯ki 靠神经网络，关了就是 GNRPA。
func (e ExamConfig) Algos(mode string) (fast, search string) {
	fast, search = AlgoUINet, AlgoGNRPA
	if mode == "hif" {
		fast = AlgoSoki
		if strings.EqualFold(strings.TrimSpace(os.Getenv(hifSearchEnv)), "net") {
			search = AlgoBigSoki
		}
	}
	if e.NeuralOff {
		fast, search = AlgoRules, AlgoGNRPA
	}
	return fast, search
}

// Hint 是选算法那里的一句说明（用时、得分都是实测，见设置页的算法对比；带 kit.Rich 的强调）。
func (e ExamConfig) Hint(mode string) string {
	fast, search := e.Algos(mode)
	switch {
	case e.NeuralOff:
		return "神经网络出牌模型已关闭，仅可使用社区规则或 GNRPA"
	case search == AlgoBigSoki:
		return "推荐 **大薯ki**：得分较薯ki 高约 11%，每步多数在 1 秒内"
	}
	if mode == "hif" {
		return "每步用时：" + fast + " 约 0.015 秒，GNRPA 约 5 秒（本战 15 秒）"
	}
	return "每步用时：" + fast + " 约 0.015 秒，GNRPA 约 5 秒"
}

// 开局页标题旁的设备下拉（12-27 用户：直接让它全局生效，并写明是全局改动）。由设置插件实现、main 接上；没接时不画、不写设备名。
var (
	DeviceControl func(c *ui.Context, h plugin.Host)
	DeviceName    func() string
	// DeviceSwitching 是正在保存新选的设备：这时不能开局，不然会用旧设备。
	DeviceSwitching func() bool
)
