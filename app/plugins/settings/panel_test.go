package settings

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// openTab 打开设置页的某一栏（够高，不用滚动）。
func openTab(t *testing.T, st Settings, route string) (*fake, *plugintest.Host, *ui.Tester) {
	t.Helper()
	st.Provider, st.WizardDone = "deepseek", true
	f := &fake{s: st, secrets: map[string]string{}, ready: true}
	p := New(f.deps()).Plugin()
	h := plugintest.New(map[string]string{})
	h.HomeDir = t.TempDir()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, route) }), 880, 4200)
	tt.Frame()
	tt.Frame()
	return f, h, tt
}

func click(t *testing.T, tt *ui.Tester, label string) {
	t.Helper()
	if err := tt.Click(label); err != nil {
		t.Fatalf("点「%s」：%v %q", label, err, tt.Texts())
	}
	tt.Frame()
}

// 每个 route 都到对应的一栏；以前的 general / model / game / env 照旧能用。
func TestSettingsRoutes(t *testing.T) {
	for route, want := range map[string]string{"": "启动页面", "general": "操作权限", "start": "默认模式", "exam": "算法对比", "engine": examEngineLabel,
		"produce": "培育结束 LIVE", "model": produceAILabel, "game": "断线自动登录（可选）", "env": "更新资料库"} {
		if _, _, tt := openTab(t, Settings{}, route); !tt.HasText(want) {
			t.Errorf("route=%q 要看得到「%s」：%q", route, want, tt.Texts())
		}
	}
}

// 同一栏连着从别处打开两次（中间切走过）也要切过去。
func TestSettingsReopenSameRoute(t *testing.T) {
	f := &fake{s: Settings{Provider: "deepseek", WizardDone: true}, secrets: map[string]string{}, ready: true}
	s := New(f.deps())
	h := plugintest.New(map[string]string{})
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.panel(c, h, "exam") }), 880, 3000)
	tt.Frame()
	click(t, tt, "培育")
	if s.tab != tabProduce {
		t.Fatalf("tab=%d", s.tab)
	}
	s.Plugin().OnOpen("exam")
	tt.Frame()
	if s.tab != tabStart {
		t.Errorf("再打开要切回「开局默认」：tab=%d", s.tab)
	}
}

// 培育：所有开关和选项存成原来的键；没点过的不写缺省值（旧 settings.json 照旧）。
func TestProduceTabSaves(t *testing.T) {
	f, _, tt := openTab(t, Settings{}, "produce")
	if got := f.s; got.UserWait != "" || got.Live != "" || got.UnreadStory != "" || got.RetryMax != "" {
		t.Fatalf("只是打开不该写任何值：%+v", got)
	}
	if !tt.HasText("最长等待 1 分钟") {
		t.Errorf("缺省等待 1 分钟：%q", tt.Texts())
	}
	click(t, tt, "3 分钟")
	click(t, tt, "暂停等待")
	click(t, tt, "1 次")
	if !tt.HasText("最长等待 3 分钟") {
		t.Error("「手动接管」的说明没跟着改")
	}
	click(t, tt, "高级 · 查找与扫描")
	for _, l := range []string{retryHandoffLabel, hifGuidesLabel, gkmsLabel, formationReservedLabel, scanBeforeStartLabel, cardFilterIdolLabel, cardFilterSupportLabel, memoryScanResumeLabel, memorySlicesLabel} {
		click(t, tt, l)
	}
	g := f.s
	if g.UserWait != "180" || g.UnreadStory != "stop" || g.RetryMax != "1" || !g.RetryHandoff || !g.HifGuides || !g.GkmsOff || !g.FormationAnySlot ||
		!g.ScanBeforeStart || !g.CardSearchFilterIdol || !g.CardSearchFilterSupport || !g.MemoryScanResumeOff || !g.MemorySlicesOff {
		t.Fatalf("%+v", g)
	}
	// 关了增量扫描：靠它的两项灰掉，存着的值不动
	_ = tt.Click(scanBeforeStartLabel)
	_ = tt.Click(memoryScanResumeLabel)
	tt.Frame()
	if !f.s.ScanBeforeStart || !f.s.MemoryScanResumeOff {
		t.Errorf("灰掉的开关点不动：%+v", f.s)
	}
}

// 神经网络模型关掉后「常驻」灰掉，存着的偏好不动。
func TestExamNeuralToggles(t *testing.T) {
	f, _, tt := openTab(t, Settings{ExamEngineGakumas: true}, "engine")
	click(t, tt, examUINetResidentLabel)
	click(t, tt, examUINetLabel)
	if !f.s.ExamUINetOff || !f.s.ExamUINetResident || !f.s.ExamEngineGakumas {
		t.Fatalf("%+v", f.s)
	}
	_ = tt.Click(examUINetResidentLabel)
	tt.Frame()
	if !f.s.ExamUINetResident {
		t.Fatal("灰掉的开关点不动")
	}
	if !tt.HasText("由独立考试引擎接管") {
		t.Errorf("引擎开着：%q", tt.Texts())
	}
}

// 12-27 用户：独立考试引擎和种子反推合成一个开关，两个键一起写；反推要审查日程，一起打开。
func TestExamEngineOneSwitch(t *testing.T) {
	f, _, tt := openTab(t, Settings{}, "engine")
	texts := strings.Join(tt.Texts(), "\n")
	for _, want := range []string{"实验功能", "反推随机种子", "提升超 50%", "红玩算法", "单独标记", "不计入正常战绩"} {
		if !strings.Contains(texts, want) {
			t.Errorf("没写 %q", want)
		}
	}
	click(t, tt, examEngineLabel)
	if !f.s.ExamEngineGakumas || !f.s.ExamEngineSeedlock || !f.s.ExamScheduleProbe {
		t.Fatalf("开：%+v", f.s)
	}
	if !tt.HasText(examProbeEngineOnNote) {
		t.Errorf("审查日程要写明已自动开启：%q", tt.Texts())
	}
	_ = tt.Click(examProbeLabel)
	tt.Frame()
	if !f.s.ExamScheduleProbe {
		t.Error("反推要用时审查日程关不掉")
	}
	click(t, tt, examEngineLabel)
	if f.s.ExamEngineGakumas || f.s.ExamEngineSeedlock {
		t.Fatalf("关：%+v", f.s)
	}
}

// 以前只开了引擎、没开种子还原的：不替用户改，写明现在是普通搜索。
func TestExamEngineLegacyWithoutSeed(t *testing.T) {
	f, _, tt := openTab(t, Settings{ExamEngineGakumas: true}, "engine")
	if f.s.ExamEngineSeedlock || f.s.ExamScheduleProbe {
		t.Fatalf("只是打开不该改：%+v", f.s)
	}
	if !tt.HasText(examEngineNoSeedText) {
		t.Errorf("要写明没启用种子反推：%q", tt.Texts())
	}
}

// 开局默认：写 start-prefs.json，以前的内容保留；算法名按实际用的写。
func TestStartDefaultsSave(t *testing.T) {
	t.Setenv("HIRO_HIF_SEARCH", "net")
	f := &fake{s: Settings{Provider: "deepseek", WizardDone: true}, secrets: map[string]string{}, ready: true}
	p := New(f.deps()).Plugin()
	h := plugintest.New(map[string]string{})
	h.HomeDir = t.TempDir()
	path := filepath.Join(h.HomeDir, "start-prefs.json")
	if err := os.WriteFile(path, []byte(`{"exam_search":{"hif-q":{"q1":true}},"boost":true}`), 0o644); err != nil {
		t.Fatal(err)
	}
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "start") }), 880, 3000)
	tt.Frame()
	if !tt.HasText("大薯ki") || !tt.HasText("推荐 大薯ki") || !tt.HasText("UINet 2.2") {
		t.Fatalf("%q", tt.Texts())
	}
	click(t, tt, "活动模式")
	click(t, tt, "H.I.F：选拔通过后继续本战")
	click(t, tt, "LEGEND")
	got := common.LoadStartPrefs(h.HomeDir)
	if !common.On(got.Boost) || !common.On(got.Event) || !common.On(got.ThenMain) || got.HajimeDiff != "legend" || got.NiaDiff != "" || got.Mode != "" || !got.ExamSearch["hif-q"]["q1"] {
		t.Fatalf("%+v", got)
	}
}

func TestExamAlgoNames(t *testing.T) {
	for _, c := range []struct {
		env, mode  string
		off        bool
		fast, slow string
	}{
		{"net", "hif", false, "薯ki", "大薯ki"}, {"", "hif", false, "薯ki", "GNRPA"}, {"net", "nia", false, "UINet 2.2", "GNRPA"},
		{"net", "hif", true, "社区规则", "GNRPA"}, {"", "hajime", true, "社区规则", "GNRPA"},
	} {
		t.Setenv("HIRO_HIF_SEARCH", c.env)
		if a, b := (common.ExamConfig{NeuralOff: c.off}).Algos(c.mode); a != c.fast || b != c.slow {
			t.Errorf("%+v：%s / %s", c, a, b)
		}
	}
}

// 操作权限在设置页也能换：交给宿主（第一次切「全自动」由宿主先问）；宿主没接时只写现在是哪一档。
func TestPermissionRow(t *testing.T) {
	_, _, tt := openTab(t, Settings{}, "general")
	if !tt.HasText("低风险自动") || !tt.HasText("扫描、日常自动执行；开局、覆盖编成需确认") {
		t.Errorf("没设过 = 低风险自动：%q", tt.Texts())
	}
	f := &fake{s: Settings{Provider: "deepseek", WizardDone: true}, secrets: map[string]string{}, ready: true}
	d := f.deps()
	got := ""
	d.ChoosePermission = func(l string) { got = l }
	p := New(d).Plugin()
	h := plugintest.New(map[string]string{})
	tt = ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 880, 900)
	tt.Frame()
	click(t, tt, "低风险自动")
	click(t, tt, "全自动")
	if got != "all" || f.s.Permission != "" {
		t.Errorf("换档交给宿主：%q %q", got, f.s.Permission)
	}
}

// 培育结束 LIVE 用下拉选，值照旧。
func TestLiveDropdown(t *testing.T) {
	f, _, tt := openTab(t, Settings{}, "produce")
	click(t, tt, "播放，自动选择照片")
	click(t, tt, "跳过，手动选择照片")
	if f.s.Live != "pick" {
		t.Errorf("live=%q", f.s.Live)
	}
}

// 设了 HIRO_PREVIEW_OUT 才画：设置页六栏各一张（界面验收用，PNG 不进仓库）
func TestPreviewSettingsTabs(t *testing.T) {
	if os.Getenv("HIRO_PREVIEW_OUT") == "" {
		t.Skip("没设 HIRO_PREVIEW_OUT")
	}
	t.Setenv("HIRO_HIF_SEARCH", "net")
	for route, height := range map[string]int{"general": 480, "engine": 1750, "produce": 1100, "model": 1000, "game": 900, "env": 700} {
		_, _, tt := openTab(t, Settings{Model: "deepseek-flash", HasKey: true}, route)
		tt.SetSize(880, height)
		tt.Frame()
		shoot(t, tt, "set-"+route)
	}
}

// 算法对比表的「用途」跟着实际用的算法走。
func TestAlgoPurposeFollowsConfig(t *testing.T) {
	big, gnrpa := algoRows[0], algoRows[4]
	for _, tc := range []struct {
		env         string
		off         bool
		big, search string
	}{{"net", false, "H.I.F（推荐）", "初、N.I.A、偶像之路"}, {"net", true, "H.I.F（未启用）", "H.I.F、初、N.I.A、偶像之路"}, {"", false, "H.I.F（未启用）", "H.I.F、初、N.I.A、偶像之路"}} {
		t.Setenv("HIRO_HIF_SEARCH", tc.env)
		exam := common.ExamConfig{NeuralOff: tc.off}
		if b, g := algoPurpose(big, exam), algoPurpose(gnrpa, exam); b != tc.big || g != tc.search {
			t.Errorf("%+v：%q %q", tc, b, g)
		}
	}
}

// 算法对比表的着色标记要被解析掉，不能原样显示出来。
func TestAlgoTableHidesMarkup(t *testing.T) {
	_, _, tt := openTab(t, Settings{}, "engine")
	if !tt.HasText("+22%") || !tt.HasText("−11% *") {
		t.Errorf("%q", tt.Texts())
	}
	for _, s := range tt.Texts() {
		if strings.Contains(s, "++") || strings.Contains(s, "--") || strings.Contains(s, "~~") || strings.Contains(s, "**") {
			t.Errorf("标记没解析：%q", s)
		}
	}
}
