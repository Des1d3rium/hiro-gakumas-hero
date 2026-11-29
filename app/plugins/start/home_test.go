package start

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"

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
	if !tt.HasText("已选 6 / 8 项") || !tt.HasText("将按顺序做 6 项；不花钱") { // 缺省：商店没东西买、扭蛋不抽，都不勾（设计稿）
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
	if !strings.Contains(got, "run start daily --items activity_funds,assignment,contest,mission_reward,club_reward") {
		t.Fatalf("不勾礼物、扭蛋不抽：%q（%v）", got, h.RunArgs_)
	}
	// 记住了：下次打开还是不勾礼物
	b, err := os.ReadFile(filepath.Join(home, "daily-prefs.json"))
	if err != nil || !strings.Contains(string(b), `"skip": "presents,shop"`) {
		t.Fatalf("没记住：%v %s", err, b)
	}
	_, tt2, _ := dailyDialogOf(t, home)
	if !tt2.HasText("已选 5 / 8 项") {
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

// #248 复审：「全选」不碰要花钱的扭蛋和商店，按设好的来
func TestDailySelectAllLeavesSpendingAlone(t *testing.T) {
	_, tt, last := dailyDialogOf(t, t.TempDir())
	if err := plugintest.ClickButton(tt, "全不选"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if err := plugintest.ClickButton(tt, "全选"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !tt.HasText("已选 6 / 8 项") {
		t.Errorf("全选只勾不花钱的 6 项：%q", tt.Texts())
	}
	_ = plugintest.ClickButton(tt, "开始")
	tt.Frame()
	if got := strings.Join(last(), " "); !strings.Contains(got, "--coin-gacha off") || !strings.Contains(got, "--shop off") {
		t.Errorf("全选不能打开扭蛋、商店：%q", got)
	}
}

// #248 复审：勾上商店却没东西买时，缺省买推荐（只花金币），底部写会花什么
func TestDailyCheckShopDefaultsToRecommended(t *testing.T) {
	_, tt, _ := dailyDialogOf(t, t.TempDir())
	if err := tt.Click("商店"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !tt.HasText("将按顺序做 7 项；会花金币（推荐商品），不花钻石") {
		t.Errorf("勾上商店：%q", tt.Texts())
	}
}

// #248 复审：开局页选日常、一项没选时不能发起（原来发 --items ""，后端当成全做）
func TestDailyNothingChosenNoArgs(t *testing.T) {
	s := &state{}
	for i, m := range modes {
		if m.id == "daily" {
			s.mode = i
		}
	}
	for _, t := range dailyTasks {
		s.setTask(t.id, false)
	}
	if a, why := s.args(); a != nil || why == "" {
		t.Errorf("一项没选：%q %q", a, why)
	}
}

// #248 复审：有任务在跑时日常弹窗开不了始（勾选照样能改、记住）
func TestDailyDialogBlockedWhileLive(t *testing.T) {
	h, tt, _ := dailyDialogOf(t, t.TempDir())
	h.Live = "j9"
	tt.Frame()
	if !tt.HasText("有任务在跑，跑完再开始（勾选会先记住）") {
		t.Errorf("要说为什么开不了：%q", tt.Texts())
	}
	_ = plugintest.ClickButton(tt, "开始")
	tt.Frame()
	if len(h.RunArgs_) != 0 {
		t.Errorf("有任务在跑不能开始：%v", h.RunArgs_)
	}
}

// #248 复审：开始培育弹窗不预选（开局、续打都用掉培育次数）；有任务在跑时开不了始
func TestProduceDialogNoPreselectAndLive(t *testing.T) {
	h, p := host(), New()
	tt := produceDialog(t, h, p)
	if !tt.HasText("先选一种开始方式") {
		t.Errorf("不预选：%q", tt.Texts())
	}
	_ = plugintest.ClickButton(tt, "开始培育")
	tt.Frame()
	if len(h.RunArgs_) != 0 {
		t.Fatalf("没选不能开始：%v", h.RunArgs_)
	}
	h.Live = "j9"
	if err := plugintest.ClickButton(tt, "接着游戏里正在进行的培育"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !tt.HasText("有任务在跑，跑完再开始") {
		t.Errorf("有任务在跑：%q", tt.Texts())
	}
	_ = plugintest.ClickButton(tt, "开始培育")
	tt.Frame()
	if len(h.RunArgs_) != 0 {
		t.Errorf("有任务在跑不能开始：%v", h.RunArgs_)
	}
}

// #248 复审：读最近几局失败时保留上次读到的（原来清空，「接着打」就退回 H.I.F）
func TestLoadRecentFailureKeepsPrevious(t *testing.T) {
	h := host()
	s := &state{}
	s.loadRecent(h)
	if len(s.recent) == 0 {
		t.Fatal("先读到")
	}
	h.Resp["run status"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "service_down", Message: "服务没开"}}
	s.recentAt = time.Time{}
	s.loadRecent(h)
	if len(s.recent) == 0 || recentProduceKind(s.recent) != "nia" {
		t.Errorf("读失败要保留上次的：%v", s.recent)
	}
}
