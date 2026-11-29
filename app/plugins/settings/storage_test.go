package settings

import (
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

const storageJSON = `{"home": "C:/hiro", "total": 1100000000,
 "categories": [{"id": "shots", "bytes": 1000000000}, {"id": "logs", "bytes": 43000000}, {"id": "cache", "bytes": 33000000},
  {"id": "review", "bytes": 4700000}, {"id": "record", "bytes": 8000000}, {"id": "other", "bytes": 6000000}],
 "jobs": [
  {"id": "20261127-222020-b1cd", "kind": "hajime", "state": "done", "summary": "接着打进行中的「初」培育（刷回忆）", "started_at": 1795836020, "ended_at": 1795837757,
   "running": false, "resumable": false, "shots": 496000000, "shot_count": 2059, "record": 4000000, "review": 2400000, "total": 502400000},
  {"id": "20261127-015201-5608", "kind": "hif", "state": "failed", "summary": "开一局 H.I.F", "started_at": 1795780000, "ended_at": 1795781000,
   "running": false, "resumable": true, "shots": 1300000, "shot_count": 40, "record": 200000, "review": 0, "total": 1500000},
  {"id": "20261127-184747-202e", "kind": "daily", "state": "done", "summary": "领日常奖励", "started_at": 1795823000, "ended_at": 1795823400,
   "running": false, "resumable": false, "shots": 3200000, "shot_count": 16, "record": 10000, "review": 0, "total": 3210000}]}`

func storageTester(t *testing.T) (*fake, *plugintest.Host, *ui.Tester) {
	t.Helper()
	f := &fake{s: Settings{Provider: "deepseek", WizardDone: true}, secrets: map[string]string{}, ready: true}
	p := New(f.deps()).Plugin()
	h := plugintest.New(map[string]string{
		"storage usage":  storageJSON,
		"storage delete": `{"freed": 497000000, "deleted": ["20261127-222020-b1cd"], "kept_record": [], "skipped": []}`,
	})
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "storage") }), 820, 4000)
	tt.Frame()
	tt.Frame()
	return f, h, tt
}

// 用户 11-28：看得到占了多少、都是什么。
func TestStorageShowsTotalsAndJobs(t *testing.T) {
	_, _, tt := storageTester(t)
	for _, s := range []string{"一共占了", "1.10 GB", "对局截图", "1.00 GB", "运行日志", "对局记录", "能接着打", "2059 张截图", "502 MB", "不保存（缺省）"} {
		if !tt.HasText(s) {
			t.Errorf("没有 %q", s)
		}
	}
}

// 勾一局 → 只删截图 → 确认框 → 删除：调 storage delete，删完重读。
func TestStorageDeleteShotsAsksFirst(t *testing.T) {
	_, h, tt := storageTester(t)
	if err := plugintest.ClickButton(tt, "只删截图"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if h.Called("storage delete") {
		t.Fatal("没选就删了")
	}
	a, ok := tt.AccessByRole(ui.RoleCheckBox, "选中 11-27 22:20 接着打进行中的「初」培育（刷回忆）")
	if !ok {
		t.Fatal("没有勾选框")
	}
	tt.ClickAt(a.Bounds.X+a.Bounds.W/2, a.Bounds.Y+a.Bounds.H/2)
	tt.Frame()
	if !tt.HasText("已选 1 项") {
		t.Fatal("没选上")
	}
	if err := plugintest.ClickButton(tt, "只删截图"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !tt.HasText("删掉 1 项的截图？") || h.Called("storage delete") {
		t.Fatal("要先弹确认框")
	}
	if err := plugintest.ClickButton(tt, "删除"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	tt.Frame()
	var got string
	for _, c := range h.Calls {
		if strings.HasPrefix(strings.Join(c, " "), "storage delete") {
			got = strings.Join(c, " ")
		}
	}
	if got != "storage delete --jobs 20261127-222020-b1cd --what shots" {
		t.Errorf("调的是 %q", got)
	}
	if !tt.HasText("删好了，腾出 497 MB") {
		t.Error("没说删了多少")
	}
}

// 「保存什么」改了就存进 settings.json（Python 端读 shots / daily_shots / log_days / storage_cap）。
func TestStoragePrefsSave(t *testing.T) {
	f, _, tt := storageTester(t)
	if err := tt.Click("全部保存（开发用）"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if f.s.Shots != "all" || f.s.DailyShots != "" || f.s.ErrorShotsOff {
		t.Errorf("存的是 %+v", f.s)
	}
	if err := tt.Click("截图不保存时，停机、出错还是留下最后 30 张画面（约 8 MB，查问题用）"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !f.s.ErrorShotsOff {
		t.Error("出错留画面没关掉")
	}
}

func TestSizeText(t *testing.T) {
	for b, want := range map[int64]string{0: "—", 900: "1 KB", 260_000: "0.3 MB", 43_000_000: "43 MB", 1_095_233_110: "1.10 GB"} {
		if got := SizeText(b); got != want {
			t.Errorf("%d → %q，要 %q", b, got, want)
		}
	}
}

// CodeRabbit #215：读占用的途中任务开始 / 结束了，这次读回来的作废，下一帧重读。
func TestStorageReloadWhenJobChangesDuringLoad(t *testing.T) {
	f := &fake{s: Settings{Provider: "deepseek", WizardDone: true}, secrets: map[string]string{}, ready: true}
	s := New(f.deps())
	h := plugintest.New(map[string]string{"storage usage": storageJSON})
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.panel(c, h, "storage") }), 820, 4000)
	tt.Frame()
	st := &s.storage
	st.loading = true // 假装还在读
	h.Live = "20261129-000000-abcd"
	tt.Frame()
	if !st.stale || st.data == nil {
		t.Fatalf("读的途中任务变了：要记过期、先留着旧数据（stale=%v）", st.stale)
	}
	st.loading = false
	s.loadStorage(h) // 读完：过期的这份丢掉
	if st.stale || st.data != nil {
		t.Fatalf("过期的结果要丢掉（stale=%v data=%v）", st.stale, st.data != nil)
	}
	tt.Frame()
	if st.data == nil {
		t.Fatal("下一帧要重读")
	}
}

// CodeRabbit #215：勾了培育的一局再切到「日常」：之前勾的清掉，不会被看不见地一起删。
func TestStorageKindSwitchClearsSelection(t *testing.T) {
	_, _, tt := storageTester(t)
	a, ok := tt.AccessByRole(ui.RoleCheckBox, "选中 11-27 22:20 接着打进行中的「初」培育（刷回忆）")
	if !ok {
		t.Fatal("没有勾选框")
	}
	tt.ClickAt(a.Bounds.X+a.Bounds.W/2, a.Bounds.Y+a.Bounds.H/2)
	tt.Frame()
	if !tt.HasText("已选 1 项") {
		t.Fatal("没选上")
	}
	if err := tt.Click("日常"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if tt.HasText("已选 1 项") {
		t.Error("换了分类还留着之前勾的")
	}
}
