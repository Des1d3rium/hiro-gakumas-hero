package shell

import (
	"fmt"
	"testing"
	"time"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// homeFx 是首页测试的假环境：一个插件报准备状态、给两个入口，run status 由 status 给。
type homeFx struct {
	gameOK bool
	busy   bool   // 正在检测游戏连接
	events string // 覆盖 run events
	status string
	fixed  []string // 被点的入口 / 下一步
	probed int
}

func (f *homeFx) app(t *testing.T) (*App, *SyncRunner, *fakeCall, *ui.Tester) {
	t.Helper()
	reg := viewReg()
	reg.Add(&plugin.Plugin{ID: "cockpit", Name: "运行状态", Panel: func(c *ui.Context, _ plugin.Host, route string) { ui.Text(c, "运行状态页"+route) }})
	reg.Add(&plugin.Plugin{ID: "home-fx",
		Checks: func(plugin.Host) []plugin.Check {
			g := plugin.Check{Name: "游戏", Value: "学マス（PlayCover）已连接", OK: true}
			if !f.gameOK {
				g = plugin.Check{Name: "游戏", Value: "没连上游戏", Fix: "检测连接", Busy: f.busy, Run: func(plugin.Host) { f.probed++ }}
			}
			return []plugin.Check{g, {Name: "AI 模型", Value: "DeepSeek", OK: true, Option: true}}
		},
		Starters: func(plugin.Host) []plugin.Starter {
			return []plugin.Starter{
				{Label: "开始培育", Sub: "上次：初 · 藤田ことね", Idol: "藤田ことね", Run: func(plugin.Host) { f.fixed = append(f.fixed, "开始培育") }},
				{Label: "领日常奖励", Sub: "已选 6 项", Run: func(plugin.Host) { f.fixed = append(f.fixed, "领日常奖励") }},
			}
		}})
	status := f.status
	if status == "" {
		status = `{"current":null,"recent":[]}`
	}
	events := f.events
	if events == "" {
		events = `{"state":"running","events":[{"seq":0,"t":1795999000,"type":"step","step":3,"page":"CONSULT","source":"gnrpa","text":"买「青汁」"}]}`
	}
	call := &fakeCall{resp: map[string]hiroapi.Result{"run status": ok(status), "run events": ok(events)}}
	run := &SyncRunner{}
	a := New(Deps{Call: call.Call, Threads: newMem(), Run: run, Home: "/tmp/hiro-test", Now: func() time.Time { return fixedNow },
		OpenIn: func() string { return "" }}, reg)
	tt := ui.NewTester(a.View, 1280, 800)
	a.PollJobs()
	run.Drain()
	tt.Frame()
	return a, run, call, tt
}

func at(d time.Duration) int64 { return fixedNow.Add(-d).Unix() }

// 11-30 界面美化：首页第一次用（游戏没连上）写「先连上游戏」，主按钮是检测连接；入口照样能点开（弹窗里也写原因）。
func TestHomeSetupGivesNextStep(t *testing.T) {
	f := &homeFx{}
	a, _, call, tt := f.app(t)
	if !tt.HasText("先连上游戏") || !tt.HasText("没连上游戏") {
		t.Fatalf("第一次用：%q", tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "检测连接"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if f.probed != 1 {
		t.Errorf("点检测连接要调插件的下一步：%d", f.probed)
	}
	if err := plugintest.ClickButton(tt, "开始培育"); err != nil {
		t.Fatal(err)
	}
	if len(f.fixed) != 1 || f.fixed[0] != "开始培育" {
		t.Errorf("入口照样能点：%v", f.fixed)
	}
	if call.called("run start") || a.Mode() != ModePages {
		t.Errorf("首页不能自己发命令：%v", call.calls)
	}
}

// 空闲：准备状态一行写清（游戏已连接），两个入口；点开始培育走插件的入口（先弹窗，不直接发命令）。
func TestHomeIdle(t *testing.T) {
	f := &homeFx{gameOK: true, status: fmt.Sprintf(`{"current":null,"recent":[{"id":"j5","kind":"hajime","state":"done","summary":"初 · 藤田ことね","started_at":%d,"ended_at":%d}]}`, at(3*time.Hour), at(2*time.Hour))}
	_, _, call, tt := f.app(t)
	for _, s := range []string{"学マス（PlayCover）已连接", "上次：初 · 藤田ことね", "最近", "初 · 藤田ことね", "昨天 23:30"} {
		if !tt.HasText(s) {
			t.Errorf("空闲首页没有 %q：%q", s, tt.Texts())
		}
	}
	if n := countText(tt, "开始"); n != 1 { // 空闲时开始培育那张卡就是主操作，只这一个
		t.Errorf("空闲时要有且只有一个主操作「开始」：%d", n)
	}
	if err := plugintest.ClickButton(tt, "开始培育"); err != nil {
		t.Fatal(err)
	}
	if len(f.fixed) != 1 || call.called("run start") {
		t.Errorf("开始培育走入口：%v %v", f.fixed, call.calls)
	}
}

// 有任务在跑：主卡写这局、最近一步和谁定的，「查看运行状态」去运行状态页；两个入口写为什么现在开始不了。
func TestHomeRunning(t *testing.T) {
	f := &homeFx{gameOK: true, status: fmt.Sprintf(`{"current":{"id":"j7","kind":"hajime","state":"running","summary":"初 · 月村手毬","started_at":%d},"recent":[]}`, at(12*time.Minute))}
	a, run, _, tt := f.app(t)
	a.PollJobs()
	run.Drain()
	tt.Frame()
	for _, s := range []string{"运行中", "初 · 月村手毬", "现在：相谈", "算法", "买「青汁」", "已用时 12 分钟", "任务进行中，跑完再开始"} {
		if !tt.HasText(s) {
			t.Errorf("在跑没有 %q：%q", s, tt.Texts())
		}
	}
	if tt.HasText("藤田ことね") {
		t.Error("在跑时不写上一局的偶像")
	}
	if tt.HasText("任务运行中 · 查看") {
		t.Error("首页自己画在跑的那局，顶上的进度条不再画第二遍")
	}
	if err := plugintest.ClickButton(tt, "查看运行状态"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if a.ui.pagePlugin != "cockpit" || a.ui.pageRoute != "job:j7" {
		t.Errorf("去运行状态页：%s %s", a.ui.pagePlugin, a.ui.pageRoute)
	}
}

// 上一局出错：写原因和下一步；「知道了」之后不再提醒；超过一天的不提醒。
func TestHomeFailed(t *testing.T) {
	st := fmt.Sprintf(`{"current":null,"recent":[{"id":"j6","kind":"daily","state":"failed","summary":"领日常奖励","started_at":%d,"ended_at":%d,"reason":"领礼物后 60 秒没回到首页"}]}`, at(time.Hour), at(50*time.Minute))
	f := &homeFx{gameOK: true, status: st}
	a, _, _, tt := f.app(t)
	for _, s := range []string{"领日常奖励没做完", "领礼物后 60 秒没回到首页", "重新领日常奖励", "查看出错经过"} {
		if !tt.HasText(s) {
			t.Errorf("出错没有 %q：%q", s, tt.Texts())
		}
	}
	if err := plugintest.ClickButton(tt, "重新领日常奖励"); err != nil {
		t.Fatal(err)
	}
	if len(f.fixed) != 1 || f.fixed[0] != "领日常奖励" {
		t.Errorf("重新领走日常弹窗：%v", f.fixed)
	}
	if err := plugintest.ClickButton(tt, "知道了"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if tt.HasText("领日常奖励没做完") || tt.HasText("查看出错经过") {
		t.Errorf("知道了之后不再提醒：%q", tt.Texts())
	}
	_ = a
	old := &homeFx{gameOK: true, status: fmt.Sprintf(`{"current":null,"recent":[{"id":"j6","kind":"daily","state":"failed","started_at":%d,"ended_at":%d}]}`, at(30*time.Hour), at(29*time.Hour))}
	_, _, _, tt2 := old.app(t)
	if tt2.HasText("没做完") {
		t.Error("超过一天的不在首页提醒")
	}
}

// 对话里有确认卡在等：首页写「有 1 件事等你确认」，「去确认」切到那个对话。
func TestHomePendingGoesToChat(t *testing.T) {
	f := &homeFx{gameOK: true}
	a, _, _, tt := f.app(t)
	th := a.NewThread()
	th.Title = "帮我用手毬打一把初"
	th.Messages = append(th.Messages, &Message{ID: "m1", Role: "agent", Cards: []plugin.Card{ConfirmCard(hiroapi.Pending{ID: "p1", Command: "run start", Summary: "开一局初", ExpiresAt: 4102444800})}})
	a.SetMode(ModePages)
	tt.Frame()
	for _, s := range []string{"有 1 件事等你确认", "AI 助手准备做：开一局初", "在 AI 助手对话「帮我用手毬打一把初」里"} {
		if !tt.HasText(s) {
			t.Errorf("待确认没有 %q：%q", s, tt.Texts())
		}
	}
	if err := plugintest.ClickButton(tt, "去确认"); err != nil {
		t.Fatal(err)
	}
	if a.Mode() != ModeChat || a.Current() != th {
		t.Errorf("去确认切到那个对话：%s", a.Mode())
	}
}

// 四种状态都画得出来，入口都在。
func TestHomeAllStates(t *testing.T) {
	for _, f := range []*homeFx{
		{},
		{gameOK: true},
		{gameOK: true, status: fmt.Sprintf(`{"current":{"id":"j7","kind":"hajime","state":"running","summary":"初","started_at":%d},"recent":[]}`, at(time.Minute))},
		{gameOK: true, status: fmt.Sprintf(`{"current":null,"recent":[{"id":"j6","kind":"hif","state":"failed","started_at":%d,"ended_at":%d}]}`, at(time.Hour), at(time.Hour))},
	} {
		_, _, _, tt := f.app(t)
		if !tt.HasText("开始培育") || !tt.HasText("领日常奖励") {
			t.Errorf("没画入口：%q", tt.Texts())
		}
	}
}

func countText(tt *ui.Tester, s string) int {
	n := 0
	for _, x := range tt.Texts() {
		if x == s {
			n++
		}
	}
	return n
}

// CLI 给了日程进度（#263 的 turn / turns）：写「第 9 / 13 步 · 页面」；只有 turn 时不写分母。
func TestHomeRunningProgress(t *testing.T) {
	st := fmt.Sprintf(`{"current":{"id":"j7","kind":"hajime","state":"running","summary":"初 · 月村手毬","started_at":%d},"recent":[]}`, at(12*time.Minute))
	for _, c := range []struct{ ev, want string }{
		{`{"state":"running","events":[{"seq":0,"t":1795999000,"type":"step","step":30,"turn":9,"turns":13,"page":"CONSULT","source":"gnrpa","text":"买「青汁」"}]}`, "第 9 / 13 步 · 相谈"},
		{`{"state":"running","events":[{"seq":0,"t":1795999000,"type":"step","step":30,"turn":9,"page":"CONSULT","source":"gnrpa","text":"买「青汁」"}]}`, "第 9 步 · 相谈"},
	} {
		f := &homeFx{gameOK: true, status: st, events: c.ev}
		a, run, _, tt := f.app(t)
		a.PollJobs()
		run.Drain()
		tt.Frame()
		if !tt.HasText(c.want) {
			t.Errorf("要有 %q：%q", c.want, tt.Texts())
		}
	}
}

// 正在检测游戏连接：主按钮灰掉写「检测中…」，点了不再触发检测。
func TestHomeSetupProbing(t *testing.T) {
	f := &homeFx{busy: true}
	_, _, _, tt := f.app(t)
	if !tt.HasText("检测中…") {
		t.Fatalf("检测中要写出来：%q", tt.Texts())
	}
	_ = plugintest.ClickButton(tt, "检测中…")
	if f.probed != 0 {
		t.Errorf("检测中不能再点：%d", f.probed)
	}
}

// 11-30 改后 critique 第 3、4 轮：标题写这个状态独有的信息；「任务」只在空闲时写；没连上的那项标「未连接」，老用户掉线不像新手引导。
func TestHomeTitleAndTaskByState(t *testing.T) {
	done := fmt.Sprintf(`{"current":null,"recent":[{"id":"j5","kind":"hajime","state":"done","summary":"初","started_at":%d,"ended_at":%d}]}`, at(3*time.Hour), at(2*time.Hour))
	cases := []struct {
		name string
		f    *homeFx
		want []string
		not  []string
	}{
		{"第一次用", &homeFx{}, []string{"先把游戏连上", "开始前还差这几步", "未连接"}, []string{"没有任务在跑"}},
		{"老用户掉线", &homeFx{status: done}, []string{"游戏没连上", "未连接"}, []string{"开始前还差这几步"}},
		{"空闲", &homeFx{gameOK: true, status: done}, []string{"制作人，今天也来培育吧", "没有任务在跑"}, nil},
		{"在跑", &homeFx{gameOK: true, status: fmt.Sprintf(`{"current":{"id":"j7","kind":"hajime","state":"running","summary":"初","started_at":%d},"recent":[]}`, at(12*time.Minute))},
			[]string{"正在跑：初", "已用时 12 分钟"}, []string{"没有任务在跑"}},
		{"出错", &homeFx{gameOK: true, status: fmt.Sprintf(`{"current":null,"recent":[{"id":"j6","kind":"daily","state":"failed","started_at":%d,"ended_at":%d}]}`, at(time.Hour), at(time.Hour))},
			[]string{"日常没做完", "出错原因", "重新领日常奖励"}, []string{"没有任务在跑"}},
	}
	for _, c := range cases {
		a, run, _, tt := c.f.app(t)
		a.PollJobs()
		run.Drain()
		tt.Frame()
		for _, s := range c.want {
			if !tt.HasText(s) {
				t.Errorf("%s：没有 %q：%q", c.name, s, tt.Texts())
			}
		}
		for _, s := range c.not {
			if tt.HasText(s) {
				t.Errorf("%s：不该有 %q", c.name, s)
			}
		}
	}
}

// 「最近」整行能点：进这一局的运行状态（看详情、成绩、复盘）。
func TestHomeRecentOpensJob(t *testing.T) {
	f := &homeFx{gameOK: true, status: fmt.Sprintf(`{"current":null,"recent":[{"id":"j5","kind":"hajime","state":"done","summary":"初 · 藤田ことね","started_at":%d,"ended_at":%d}]}`, at(3*time.Hour), at(2*time.Hour))}
	a, _, _, tt := f.app(t)
	if err := plugintest.ClickButton(tt, "初 · 藤田ことね"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if a.ui.pagePlugin != "cockpit" || a.ui.pageRoute != "job:j5" {
		t.Errorf("点最近那一局：%s %s", a.ui.pagePlugin, a.ui.pageRoute)
	}
}
