package start

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

const hski = "i_card-skin-hski-3-0001"

// 12-23 用户：开局可以直接用游戏里第 N 号支援卡编成、第 M 号回忆编成（--support-set / --memory-set），
// 按「模式/偶像卡」记；只在新开的初 / N.I.A / H.I.F 选拔出现，号没选全时不发起。
func TestFormSetArgs(t *testing.T) {
	s := &state{mode: 1} // 初
	s.pick.Chosen = idol{ID: hski, Name: "篠澤広"}
	has := func(a []string) bool { return strings.Contains(strings.Join(a, " "), "--support-set") }
	if a, _ := s.args(); a == nil || has(a) {
		t.Fatalf("没勾不带编成号：%q", a)
	}
	s.search.formSets = map[string]formSet{"hajime/" + hski: {On: true, Support: 18, Memory: 19}}
	a, _ := s.args()
	if !strings.Contains(strings.Join(a, " "), "--support-set 18 --memory-set 19") {
		t.Errorf("勾了要带编成号：%q", a)
	}
	s.search.formSets["hajime/"+hski] = formSet{On: true, Support: 18}
	if a, why := s.args(); a != nil || !strings.Contains(why, "编成号") {
		t.Errorf("回忆编成号没选不能发起：%q %q", a, why)
	}
	s.search.formSets["hajime/"+hski] = formSet{Support: 18, Memory: 19}
	if a, _ := s.args(); has(a) {
		t.Errorf("取消勾选（号留着）不带：%q", a)
	}
	s.search.formSets["hajime/"+hski] = formSet{On: true, Support: 18, Memory: 19}
	s.resume = true
	if a, _ := s.args(); has(a) {
		t.Errorf("接着打不带：%q", a)
	}
	s.resume = false
	s.pick.Chosen = idol{ID: "i_card-skin-ttmr-3-0012", Name: "月村手毬"}
	if a, _ := s.args(); has(a) {
		t.Errorf("换一张偶像卡不沿用：%q", a)
	}

	s = &state{} // H.I.F
	s.pick.Chosen = idol{ID: hski, Name: "篠澤広"}
	s.search.formSets = map[string]formSet{"hif/" + hski: {On: true, Support: 3, Memory: 7}}
	if a, _ := s.args(); !strings.Contains(strings.Join(a, " "), "--mode qualify") || !strings.Contains(strings.Join(a, " "), "--support-set 3 --memory-set 7") {
		t.Errorf("H.I.F 选拔带编成号：%q", a)
	}
	s.hifMain = 1
	if a, _ := s.args(); has(a) {
		t.Errorf("本战不走编成：%q", a)
	}
}

// 开局页：勾上后号没选全「开始」点不动；勾选存进 start-prefs.json；存着的号开局时带上，确认卡写明用游戏里第几号。
func TestFormSetPanel(t *testing.T) {
	h, p := host(), New()
	h.HomeDir = t.TempDir()
	tt := ui.NewTester(plugintest.PageView(p, h, ""), 560, 900)
	for _, x := range []string{"初", "篠澤広"} {
		if err := tt.Click(x); err != nil {
			t.Fatalf("%s：%v %q", x, err, tt.Texts())
		}
	}
	if err := tt.Click("用游戏里现成的编成"); err != nil {
		t.Fatalf("%v %q", err, tt.Texts())
	}
	tt.Frame()
	a, _ := tt.AccessByRole(ui.RoleButton, "开始")
	_ = plugintest.ClickButton(tt, "开始")
	if !a.Disabled || len(h.RunArgs_) != 0 || !tt.HasText("选好支援卡、回忆各用第几号编成。") {
		t.Errorf("号没选全：点不动、写原因：%v %v %q", a.Disabled, h.RunArgs_, tt.Texts())
	}
	ss := searchState{}
	ss.load(h)
	if !ss.formSets["hajime/"+hski].On {
		t.Errorf("勾选要存下来：%+v", ss.formSets)
	}
	if err := tt.Click("H.I.F"); err != nil {
		t.Fatal(err)
	}
	if err := tt.Click("本战"); err != nil {
		t.Fatal(err)
	}
	if tt.HasText("用游戏里现成的编成") {
		t.Error("本战不出这一项")
	}

	prefs := `{"formation_sets":{"hajime/` + hski + `":{"on":true,"support":18,"memory":19}}}`
	if err := os.WriteFile(filepath.Join(h.HomeDir, "start-prefs.json"), []byte(prefs), 0o644); err != nil {
		t.Fatal(err)
	}
	h2, p2 := host(), New()
	h2.HomeDir = h.HomeDir
	tt = ui.NewTester(plugintest.PageView(p2, h2, ""), 560, 900)
	for _, x := range []string{"初", "篠澤広"} {
		if err := tt.Click(x); err != nil {
			t.Fatalf("%s：%v %q", x, err, tt.Texts())
		}
	}
	tt.Frame()
	if err := plugintest.ClickButton(tt, "开始"); err != nil {
		t.Fatal(err)
	}
	if len(h2.RunArgs_) != 1 || !strings.Contains(strings.Join(h2.RunArgs_[0], " "), "--support-set 18 --memory-set 19") {
		t.Fatalf("按存着的号开局：%v", h2.RunArgs_)
	}
	pd := hiroapi.Pending{Command: "hiro " + strings.Join(h2.RunArgs_[0][1:], " "), Summary: "初"}
	e, ok := p2.Explain(h2, pd)
	if !ok {
		t.Fatal("认不出 run start")
	}
	found := false
	for _, r := range e.Rows {
		if r == [2]string{"编成", "游戏里的支援卡 18 号、回忆 19 号"} {
			found = true
		}
	}
	if !found || len(e.Groups) != 0 {
		t.Errorf("确认卡写明用游戏里第几号、不列方案：%+v", e)
	}
}

// 12-23 用户：两个下拉框每项写游戏里的编成名（「3 号 · 名字」），按当前开局模式读编成登记；空的号写「空」，没名字的号只写号码。
func TestFormSetShowsSlotNames(t *testing.T) {
	h, p := host(), New()
	h.HomeDir = t.TempDir()
	h.Resp["plan slots"] = plugintest.New(map[string]string{"x": `{"support":[{"set":3,"state":"user","game_name":"感性睡"}],"memory":[{"set":9,"state":"user","name":"Hiro Hajime Vo"},{"set":12,"state":"empty","game_name":"メモリー編成 12"}]}`}).Resp["x"]
	prefs := `{"formation_sets":{"hajime/` + hski + `":{"on":true,"support":3,"memory":9},"hif/` + hski + `":{"on":true,"support":4,"memory":9}}}`
	if err := os.WriteFile(filepath.Join(h.HomeDir, "start-prefs.json"), []byte(prefs), 0o644); err != nil {
		t.Fatal(err)
	}
	tt := ui.NewTester(plugintest.PageView(p, h, ""), 560, 900)
	for _, x := range []string{"初", "篠澤広"} {
		if err := tt.Click(x); err != nil {
			t.Fatalf("%s：%v %q", x, err, tt.Texts())
		}
	}
	tt.Frame()
	if !tt.HasText("3 号 · 感性睡") || !tt.HasText("9 号 · Hiro Hajime Vo") || !h.Called("plan slots --mode hajime") {
		t.Errorf("要写编成名：%q", tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "开始"); err != nil {
		t.Fatal(err)
	}
	if len(h.RunArgs_) != 1 || !strings.Contains(strings.Join(h.RunArgs_[0], " "), "--support-set 3 --memory-set 9") {
		t.Errorf("带名字的选项照样发号码：%v", h.RunArgs_)
	}
	if err := tt.Click("H.I.F"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !h.Called("plan slots --mode hif") || !tt.HasText("4 号") {
		t.Errorf("H.I.F 选拔按 hif 读，没名字的号只写号码：%q", tt.Texts())
	}
	h3, p3 := host(), New()
	h3.HomeDir = t.TempDir()
	h3.Resp["plan slots"] = h.Resp["plan slots"]
	if err := os.WriteFile(filepath.Join(h3.HomeDir, "start-prefs.json"), []byte(`{"formation_sets":{"hajime/`+hski+`":{"on":true,"support":3,"memory":12}}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	tt = ui.NewTester(plugintest.PageView(p3, h3, ""), 560, 900)
	for _, x := range []string{"初", "篠澤広"} {
		if err := tt.Click(x); err != nil {
			t.Fatalf("%s：%v %q", x, err, tt.Texts())
		}
	}
	tt.Frame()
	if !tt.HasText("12 号 · 空") || tt.HasText("12 号 · メモリー編成 12") {
		t.Errorf("空的号写「空」：%q", tt.Texts())
	}
	if setLabel(4, nil) != "4 号" || setLabel(3, map[int]string{3: "感性睡"}) != "3 号 · 感性睡" {
		t.Error("setLabel")
	}
}

// 读编成名的途中有任务结束（审查 #668）：那次的结果作废，下次画重读，不留着改之前的名字。
func TestSlotNamesReadDuringJobEndIsDropped(t *testing.T) {
	h := host()
	h.Resp["plan slots"] = plugintest.New(map[string]string{"x": `{"support":[{"set":3,"state":"user","game_name":"旧名"}],"memory":[]}`}).Resp["x"]
	h.Hold = true
	s := &state{}
	if s.setTitles(h) != nil {
		t.Fatal("还在读")
	}
	s.setNamesGen++ // 同 OnJobEnd
	h.Release()
	if _, ok := s.setNames[modes[s.mode].id]; ok || s.setNamesLoading[modes[s.mode].id] {
		t.Fatalf("作废的结果不该留下：%v", s.setNames)
	}
	h.Hold = false
	s.setTitles(h)
	if names := s.setTitles(h); names["support"][3] != "旧名" {
		t.Errorf("下次画重读：%v", names)
	}
}
