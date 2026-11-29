package start

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// dailyDialogOf 打开首页「领日常奖励」弹窗（11-30：点了先出清单，不直接开）。
func dailyDialogOf(t *testing.T, home string) (*plugintest.Host, *ui.Tester, func() []string) {
	t.Helper()
	h := host()
	h.HomeDir = home
	p := New()
	st := p.Starters(h)
	if len(st) != 2 || st[1].Label != "领日常奖励" {
		t.Fatalf("首页第二张卡要是「领日常奖励」：%+v", st)
	}
	st[1].Run(h)
	if len(h.RunArgs_) != 0 {
		t.Fatalf("点卡不能直接开：%v", h.RunArgs_)
	}
	tt := ui.NewTester(func(c *ui.Context) { p.Overlay(c, h) }, 900, 1200)
	tt.Frame()
	last := func() []string {
		if len(h.RunArgs_) == 0 {
			return nil
		}
		return h.RunArgs_[len(h.RunArgs_)-1]
	}
	return h, tt, last
}

func TestDailyDialogListsAllTasks(t *testing.T) {
	_, tt, _ := dailyDialogOf(t, t.TempDir())
	for _, task := range dailyTasks {
		if !tt.HasText(task.name) {
			t.Errorf("清单里没有 %q：%q", task.name, tt.Texts())
		}
	}
	if !tt.HasText("已选 7 / 8 项") { // 缺省：扭蛋不抽，其余都做（和原来一样）
		t.Errorf("缺省勾选：%q", tt.Texts())
	}
}

func TestDailyDialogUncheckNarrowsItems(t *testing.T) {
	home := t.TempDir()
	h, tt, last := dailyDialogOf(t, home)
	if err := tt.Click("礼物"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if err := plugintest.ClickButton(tt, "开始"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	got := strings.Join(last(), " ")
	if !strings.Contains(got, "run start daily --items activity_funds,assignment,contest,shop,mission_reward,club_reward") {
		t.Fatalf("不勾礼物、扭蛋不抽：%q（%v）", got, h.RunArgs_)
	}
	// 记住了：下次打开还是不勾礼物
	b, err := os.ReadFile(filepath.Join(home, "daily-prefs.json"))
	if err != nil || !strings.Contains(string(b), `"skip": "presents"`) {
		t.Fatalf("没记住：%v %s", err, b)
	}
	_, tt2, _ := dailyDialogOf(t, home)
	if !tt2.HasText("已选 6 / 8 项") {
		t.Errorf("重开后沿用：%q", tt2.Texts())
	}
}

func TestDailyDialogGachaCheckboxDrivesMode(t *testing.T) {
	_, tt, last := dailyDialogOf(t, t.TempDir())
	if err := tt.Click("硬币扭蛋"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !tt.HasText("自动 1 次") {
		t.Errorf("勾上扭蛋要出选项：%q", tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "开始"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	got := strings.Join(last(), " ")
	if strings.Contains(got, "--items") || !strings.Contains(got, "--coin-gacha auto") {
		t.Errorf("全勾：不传 --items、扭蛋自动 1 次：%q", got)
	}
}

func TestDailyDialogNothingCheckedCannotStart(t *testing.T) {
	h, tt, _ := dailyDialogOf(t, t.TempDir())
	if err := plugintest.ClickButton(tt, "全不选"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !tt.HasText("至少勾选一项") {
		t.Errorf("一项没勾要说：%q", tt.Texts())
	}
	_ = plugintest.ClickButton(tt, "开始")
	tt.Frame()
	if len(h.RunArgs_) != 0 {
		t.Errorf("一项没勾不能开始：%v", h.RunArgs_)
	}
}
