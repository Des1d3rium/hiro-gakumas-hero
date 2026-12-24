package start

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// 12-23 用户：开局可以连跑 N 局（--times N）。每局都不写编成：初 / N.I.A / H.I.F 选拔要用游戏里现成的编成，
// H.I.F 本战不用；按模式记（选拔、本战分开）。
func TestTimesArgs(t *testing.T) {
	s := &state{mode: 1} // 初
	s.pick.Chosen = idol{ID: hski, Name: "篠澤広"}
	s.search.times = map[string]int{"hajime": 5}
	if a, why := s.args(); a != nil || !strings.Contains(why, "现成的编成") {
		t.Errorf("没用现成编成不能连跑：%q %q", a, why)
	}
	s.search.formSets = map[string]formSet{"hajime/" + hski: {On: true, Support: 18, Memory: 19}}
	a, label := s.args()
	if !strings.Contains(strings.Join(a, " "), "--times 5") || !strings.Contains(label, "连跑 5 局") {
		t.Errorf("连跑带 --times：%q %q", a, label)
	}
	s.search.times["hajime"] = 1
	if a, _ := s.args(); strings.Contains(strings.Join(a, " "), "--times") {
		t.Errorf("1 局不带：%q", a)
	}
	s.search.times["hajime"] = 5
	s.resume = true
	if a, _ := s.args(); strings.Contains(strings.Join(a, " "), "--times") {
		t.Errorf("接着打不带：%q", a)
	}

	s = &state{hifMain: 1} // H.I.F 本战：不用编成也能连跑
	s.pick.Chosen = idol{ID: hski, Name: "篠澤広"}
	s.search.times = map[string]int{"hif/main": 3}
	if a, _ := s.args(); !strings.Contains(strings.Join(a, " "), "--mode main") || !strings.Contains(strings.Join(a, " "), "--times 3") {
		t.Errorf("本战连跑：%q", a)
	}
	s.hifMain = 0
	if a, _ := s.args(); a == nil || strings.Contains(strings.Join(a, " "), "--times") {
		t.Errorf("选拔、本战分开记：%q", a)
	}
}

// 开局页：存着的局数开局时带上，确认卡写「连跑」；初没用现成编成时「开始」点不动、写原因。
func TestTimesPanel(t *testing.T) {
	h, p := host(), New()
	h.HomeDir = t.TempDir()
	if err := os.WriteFile(filepath.Join(h.HomeDir, "start-prefs.json"), []byte(`{"times":{"hif/main":3,"hajime":2}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	tt := ui.NewTester(plugintest.PageView(p, h, ""), 560, 900)
	for _, x := range []string{"H.I.F", "篠澤広", "本战"} {
		if err := tt.Click(x); err != nil {
			t.Fatalf("%s：%v %q", x, err, tt.Texts())
		}
	}
	tt.Frame()
	if !tt.HasText("3 局") || tt.HasText("用游戏里现成的编成") {
		t.Errorf("本战出连跑、不出编成：%q", tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "开始"); err != nil {
		t.Fatal(err)
	}
	if len(h.RunArgs_) != 1 || !strings.Contains(strings.Join(h.RunArgs_[0], " "), "--times 3") {
		t.Fatalf("按存着的局数开：%v", h.RunArgs_)
	}
	pd := hiroapi.Pending{Command: "hiro " + strings.Join(h.RunArgs_[0][1:], " "), Summary: "H.I.F 本战"}
	e, ok := p.Explain(h, pd)
	if !ok {
		t.Fatal("认不出 run start")
	}
	found := false
	for _, r := range e.Rows {
		if r[0] == "连跑" && strings.HasPrefix(r[1], "共 3 局") {
			found = true
		}
	}
	if !found {
		t.Errorf("确认卡写连跑：%+v", e.Rows)
	}

	if err := tt.Click("初"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	a, _ := tt.AccessByRole(ui.RoleButton, "开始")
	if !a.Disabled || !tt.HasText("连跑每局不写编成：勾上「用游戏里现成的编成」并选好编成号。") {
		t.Errorf("初没用现成编成不能连跑：%v %q", a.Disabled, tt.Texts())
	}
}

// 「再打一把」「重试」按任务参数重发：只打一局，服务内部的 round / again 不带。
func TestStartArgvDropsTimes(t *testing.T) {
	argv := strings.Join(common.StartArgv("hajime", map[string]any{
		"idol": hski, "times": 3.0, "round": 2.0, "again": map[string]any{"x": 1.0}, "support_set": 18.0,
	}), " ")
	if strings.Contains(argv, "--times") || strings.Contains(argv, "--round") || strings.Contains(argv, "--again") || !strings.Contains(argv, "--support-set 18") {
		t.Errorf("%s", argv)
	}
}
