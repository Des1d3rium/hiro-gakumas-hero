package start

import (
	"image/png"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

func savePrefs(t *testing.T, h *plugintest.Host, raw string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(h.HomeDir, "start-prefs.json"), []byte(raw), 0o644); err != nil {
		t.Fatal(err)
	}
}

func withExam(t *testing.T, cfg common.ExamConfig) {
	t.Helper()
	old := common.ExamSettings
	common.ExamSettings = func() common.ExamConfig { return cfg }
	t.Cleanup(func() { common.ExamSettings = old })
}

func startPage(t *testing.T, prefs string) (*plugintest.Host, *plugin.Plugin, *ui.Tester) {
	t.Helper()
	common.Shared.Reset()
	h, p := host(), New()
	h.HomeDir = t.TempDir()
	if prefs != "" {
		savePrefs(t, h, prefs)
	}
	tt := ui.NewTester(plugintest.PageView(p, h, ""), 1000, 900)
	tt.Frame()
	tt.Frame()
	return h, p, tt
}

func tap(t *testing.T, tt *ui.Tester, labels ...string) {
	t.Helper()
	for _, l := range labels {
		if err := tt.Click(l); err != nil {
			t.Fatalf("点「%s」：%v %q", l, err, tt.Texts())
		}
		tt.Frame()
	}
}

func startWith(t *testing.T, h *plugintest.Host, tt *ui.Tester, idol string) string {
	t.Helper()
	if idol != "" {
		if err := plugintest.ClickButton(tt, idol); err != nil {
			t.Fatalf("%v %q", err, tt.Texts())
		}
		tt.Frame()
	}
	n := len(h.RunArgs_)
	if err := plugintest.ClickButton(tt, "开始"); err != nil || len(h.RunArgs_) != n+1 {
		t.Fatalf("没发起：%v %q", err, tt.Texts())
	}
	return strings.Join(h.RunArgs_[n][1:], " ")
}

// 打开时按设置里的默认值：模式、难度、双倍券、活动模式、继续本战；用户选过模式后不再被拉回去。
func TestStartPageUsesDefaults(t *testing.T) {
	h, _, tt := startPage(t, `{"mode":"nia","nia_difficulty":"master","boost":true,"event":true}`)
	if !tt.HasText("第 2 场试镜") || !tt.HasText("请选择偶像卡") {
		t.Fatalf("%q", tt.Texts())
	}
	if got := startWith(t, h, tt, "篠澤広"); !strings.Contains(got, "start nia") || !strings.Contains(got, "--boost on --event on --difficulty master") {
		t.Errorf("%q", got)
	}
	tap(t, tt, "初")
	if tt.HasText("第 2 场试镜") || !tt.HasText("练习课") {
		t.Errorf("选了初：%q", tt.Texts())
	}
}

// 本局改动：标「已修改」，能恢复默认；不写回文件；任务跑起来之后恢复默认，取消（没跑起来）时留着。
func TestRunOverridesOnlyThisRun(t *testing.T) {
	h, _, tt := startPage(t, `{"boost":true}`)
	path := filepath.Join(h.HomeDir, "start-prefs.json")
	before, _ := os.ReadFile(path)
	if tt.HasText("已修改") || tt.HasText("恢复默认") {
		t.Fatalf("没改过：%q", tt.Texts())
	}
	tap(t, tt, "使用双倍券", "活动模式", "LEGEND")
	if !tt.HasText("已修改") || !tt.HasText("恢复默认") || !tt.HasText(eventMissingNote) {
		t.Errorf("%q", tt.Texts())
	}
	want := "--boost off --event on --difficulty legend"
	if got := startWith(t, h, tt, "篠澤広"); !strings.Contains(got, want) {
		t.Errorf("%q", got)
	}
	tt.Frame()
	if got := startWith(t, h, tt, ""); !strings.Contains(got, want) {
		t.Errorf("确认时取消了，本局设置要留着：%q", got)
	}
	if after, _ := os.ReadFile(path); string(after) != string(before) {
		t.Errorf("不能写回默认值：%s", after)
	}
	h.Live, h.Jobs["j9"] = "j9", &plugin.JobView{Job: &plugin.Job{ID: "j9", Kind: "hajime"}}
	tt.Frame()
	h.Live = ""
	tt.Frame()
	if got := startWith(t, h, tt, ""); !strings.Contains(got, "--boost on --event off --difficulty regular") {
		t.Errorf("跑起来之后恢复默认：%q", got)
	}
	tap(t, tt, "使用双倍券", "恢复默认")
	if tt.HasText("已修改") {
		t.Errorf("恢复默认：%q", tt.Texts())
	}
}

// 没切回开局页时任务就结束了：靠 OnJobEnd 恢复默认；别的任务结束不算。
func TestRunOverridesClearedOnJobEnd(t *testing.T) {
	h, p, tt := startPage(t, "")
	tap(t, tt, "使用双倍券")
	startWith(t, h, tt, "篠澤広")
	p.OnJobEnd(h, "a", &plugin.JobView{Job: &plugin.Job{Kind: "daily"}})
	tt.Frame()
	if !tt.HasText("已修改") {
		t.Error("别的任务结束不清")
	}
	p.OnJobEnd(h, "b", &plugin.JobView{Job: &plugin.Job{Kind: "hajime"}})
	tt.Frame()
	if tt.HasText("已修改") {
		t.Error("这一局跑完要清")
	}
}

// 考试出牌直接写算法名；改一场后参数和底部那句跟着变。
func TestExamRowsShowAlgorithms(t *testing.T) {
	t.Setenv("HIRO_HIF_SEARCH", "net")
	h, _, tt := startPage(t, `{"mode":"hif"}`)
	if !tt.HasText("推荐 大薯ki") || tt.HasText("快速") {
		t.Fatalf("%q", tt.Texts())
	}
	tap(t, tt, "大薯ki") // 第一行：选拔第 1 场
	if got := startWith(t, h, tt, "篠澤広"); !strings.Contains(got, "--exam-search q1") {
		t.Errorf("%q", got)
	}
	if !tt.HasText("考试：薯ki，选拔第 1 场使用 大薯ki") {
		t.Errorf("%q", tt.Texts())
	}
}

// 独立考试引擎接管：写明、对应场次点不动，练习课照样能选；没开种子反推时如实写。
func TestEngineTakesOver(t *testing.T) {
	withExam(t, common.ExamConfig{Engine: true, Seedlock: true})
	h, _, tt := startPage(t, "")
	if !tt.HasText("已由独立考试引擎接管") || !tt.HasText("考试按种子反推搜索出牌，以下选择不生效（练习课除外）") {
		t.Fatalf("%q", tt.Texts())
	}
	tap(t, tt, "UINet 2.2") // 第一行（中间考试）灰着
	if tt.HasText("已修改") {
		t.Error("接管的场次点不动")
	}
	if err := plugintest.ClickButton(tt, "引擎设置"); err != nil || h.Panel != [2]string{"settings", "engine"} {
		t.Errorf("%v %v", err, h.Panel)
	}
	withExam(t, common.ExamConfig{Engine: true})
	tt.Frame()
	if !tt.HasText("普通搜索出牌（未启用种子反推）") {
		t.Errorf("%q", tt.Texts())
	}
}

// 偶像筛选：点头像只留这一位，再叠稀有度没有结果时能一键清除；搜索中日文都认。
func TestIdolBoardFilters(t *testing.T) {
	_, _, tt := startPage(t, "")
	has := func(name string) bool { _, ok := tt.AccessByRole(ui.RoleButton, name); return ok }
	const temari, hiro = "【Luna say maybe】月村手毬", "篠澤広"
	if !has(temari) || !has(hiro) {
		t.Fatalf("%q", tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "筛选：月村手毬"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !has(temari) || has(hiro) {
		t.Errorf("只留月村手毬：%q", tt.Texts())
	}
	tap(t, tt, "SR")
	if !tt.HasText("没有符合条件的偶像卡。") {
		t.Errorf("%q", tt.Texts())
	}
	tap(t, tt, "清除筛选")
	if !has(temari) || !has(hiro) {
		t.Errorf("清除后全部回来：%q", tt.Texts())
	}
}

// 偶像之路：按偶像选，带层数。
func TestTowerPage(t *testing.T) {
	h, p, tt := startPage(t, "")
	tap(t, tt, "偶像之路")
	if !tt.HasText("请选择偶像") || !tt.HasText("每层最多挑战 3 次") {
		t.Fatalf("%q", tt.Texts())
	}
	tap(t, tt, "3 层", "月村手毬")
	got := startWith(t, h, tt, "")
	if got != "run start tower --idol 月村手毬 --layers 3" {
		t.Errorf("%q", got)
	}
	e, ok := p.Explain(h, hiroapi.Pending{Command: got})
	if !ok || e.Rows[len(e.Rows)-1] != [2]string{"挑战层数", "3 层"} {
		t.Errorf("%+v", e)
	}
}

// 已经点了开始、正在准备或等确认时，「开始」都点不动（12-27 用户：确认页闪出来、点了没反应）。
func TestStartDisabledWhilePending(t *testing.T) {
	h, p, tt := startPage(t, "")
	_ = plugintest.ClickButton(tt, "篠澤広")
	h.Pending_ = true
	tt.Frame()
	_ = plugintest.ClickButton(tt, "开始")
	daily := ui.NewTester(plugintest.PageView(p, h, "daily"), 900, 900)
	daily.Frame()
	_ = plugintest.ClickButton(daily, "开始日常")
	if len(h.RunArgs_) != 0 || !tt.HasText("正在准备任务，请稍候") || !daily.HasText("正在准备任务，请稍候") {
		t.Errorf("%v %q %q", h.RunArgs_, tt.Texts(), daily.Texts())
	}
}

// 窄面板（对话右侧）里同样能选、能开。
func TestNarrowPanel(t *testing.T) {
	common.Shared.Reset()
	h, p := host(), New()
	h.HomeDir = t.TempDir()
	tt := ui.NewTester(func(c *ui.Context) {
		ui.Column(c).Fill().Children(func() {
			ui.Column(c).Grow(1).Children(func() { p.Panel(c, h, "") })
			p.ActionBar(c, h, "")
		})
	}, 340, 1300)
	tt.Frame()
	tap(t, tt, "使用双倍券")
	if got := startWith(t, h, tt, "篠澤広"); !strings.Contains(got, "--boost on") {
		t.Errorf("%q", got)
	}
}

// 设了 HIRO_PREVIEW_OUT 才画（界面验收用，PNG 不进仓库）。
func TestPreviewStartPage(t *testing.T) {
	out := os.Getenv("HIRO_PREVIEW_OUT")
	if out == "" {
		t.Skip("没设 HIRO_PREVIEW_OUT")
	}
	t.Setenv("HIRO_HIF_SEARCH", "net")
	for _, x := range []struct {
		name, prefs string
		engine      bool
		do          []string
	}{
		{"hif", `{"mode":"hif","boost":true,"then_main":true}`, false, []string{"活动模式"}},
		{"hajime-engine", `{"mode":"hajime"}`, true, nil}, {"resume", `{"mode":"hajime"}`, false, []string{"继续培育", "刷回忆 · 实验功能"}},
		{"tower", `{"mode":"tower"}`, false, nil}, {"tops", `{"mode":"tops"}`, false, nil},
	} {
		withExam(t, common.ExamConfig{Engine: x.engine, Seedlock: x.engine})
		_, _, tt := startPage(t, x.prefs)
		tap(t, tt, x.do...)
		w, err := os.Create(filepath.Join(out, "start-"+x.name+".png"))
		if err != nil {
			t.Fatal(err)
		}
		_ = png.Encode(w, tt.Image())
		_ = w.Close()
	}
}

// 刷回忆：打开开关、填目标、开始（曾经一打开就崩）；底部写明；跑完一局或点「恢复默认」就关掉，不带进下一局。
func TestFarmOnlyThisRun(t *testing.T) {
	h, p, tt := startPage(t, "")
	tap(t, tt, "继续培育", "刷回忆 · 实验功能", "以 BAD、B 评价完成培育")
	if err := plugintest.ClickButton(tt, "篠澤広"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !tt.HasText("请填写刷回忆的转写目标") {
		t.Fatalf("%q", tt.Texts())
	}
	tap(t, tt, "转写目标")
	tt.Type("輝くキミへ")
	tt.Frame()
	if !tt.HasText("刷回忆（BAD、B 评价）") || !tt.HasText("恢复默认") {
		t.Errorf("底部要写明刷回忆：%q", tt.Texts())
	}
	if got := startWith(t, h, tt, ""); !strings.Contains(got, "--farm bad --farm-target 輝くキミへ") {
		t.Errorf("%q", got)
	}
	p.OnJobEnd(h, "a", &plugin.JobView{Job: &plugin.Job{Kind: "hajime"}})
	tt.Frame()
	if got := startWith(t, h, tt, ""); strings.Contains(got, "--farm") {
		t.Errorf("下一局不能还是刷回忆：%q", got)
	}
}

// 正在切换设备时不能开局：不然会用旧设备。
func TestStartLockedWhileDeviceSwitching(t *testing.T) {
	h, _, tt := startPage(t, "")
	if err := plugintest.ClickButton(tt, "篠澤広"); err != nil {
		t.Fatal(err)
	}
	on := true
	common.DeviceSwitching = func() bool { return on }
	t.Cleanup(func() { common.DeviceSwitching = nil })
	tt.Frame()
	if !tt.HasText("正在切换设备，请稍候") {
		t.Errorf("%q", tt.Texts())
	}
	_ = plugintest.ClickButton(tt, "开始")
	if len(h.RunArgs_) != 0 {
		t.Errorf("切换中不能开始：%v", h.RunArgs_)
	}
	on = false
	tt.Frame()
	if got := startWith(t, h, tt, ""); !strings.HasPrefix(got, "run start") {
		t.Errorf("%q", got)
	}
}
