package settings

import (
	"errors"
	"fmt"
	"image/color"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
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
	tt := ui.NewTester(plugintest.PageView(s.Plugin(), h, "storage"), 880, 640)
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

// #275 复核：总量占比条上真的画出彩色分段（原来色块高度是 0，条上一片空白）。
func TestStorageBarShowsSegments(t *testing.T) {
	_, _, tt := storageTester(t)
	r, ok := tt.Find("已占用")
	if !ok {
		t.Fatalf("没有总量行：%q", tt.Texts())
	}
	img := tt.Image()
	sc := float32(img.Bounds().Dx()) / 880
	same := func(x, y int, want ui.Color) bool {
		c := color.RGBAModel.Convert(img.At(x, y)).(color.RGBA)
		return c.R == want.R && c.G == want.G && c.B == want.B
	}
	left, row := int((r.X+60)*sc), -1 // 截图占了九成，条的左段是品牌橙
	for y := int((r.Y + r.H) * sc); y < int((r.Y+r.H+60)*sc) && row < 0; y++ {
		if same(left, y, kit.Brand) {
			row = y
		}
	}
	if row < 0 {
		t.Fatal("占比条左段没有截图的颜色")
	}
	// 同一行往右扫：截图后面要接着日志（Vi，约 4%）——不撑满时只有底色、没有别的分段
	for x := left; x < img.Bounds().Dx(); x++ {
		if same(x, row, kit.Vi) {
			return
		}
	}
	t.Error("占比条右段没有日志的颜色")
}

func storageTester(t *testing.T) (*fake, *plugintest.Host, *ui.Tester) {
	t.Helper()
	return storageWith(t, storageJSON, 880, 640)
}

func storageWith(t *testing.T, usage string, w, h int) (*fake, *plugintest.Host, *ui.Tester) {
	t.Helper()
	f := &fake{s: Settings{Provider: "deepseek", WizardDone: true}, secrets: map[string]string{}, ready: true}
	p := New(f.deps()).Plugin()
	host := plugintest.New(map[string]string{
		"storage usage":  usage,
		"storage delete": `{"freed": 497000000, "deleted": ["20261127-222020-b1cd"], "kept_record": [], "skipped": []}`,
	})
	host.At = time.Unix(1795837757, 0).Add(3 * 24 * time.Hour)
	tt := ui.NewTester(plugintest.PageView(p, host, "storage"), w, h)
	tt.Frame()
	tt.Frame()
	return f, host, tt
}

func pick(t *testing.T, tt *ui.Tester, name string) {
	t.Helper()
	if err := tt.Click(name); err != nil {
		t.Fatalf("点「%s」：%v %q", name, err, tt.Texts())
	}
	tt.Frame()
}

func deleteCall(h *plugintest.Host) string {
	for _, c := range h.Calls {
		if s := strings.Join(c, " "); strings.HasPrefix(s, "storage delete") {
			return s
		}
	}
	return ""
}

const hajimeRow = "选中 11-27 22:20 接着打进行中的「初」培育（刷回忆）"

// 用户 11-28：看得到占了多少、都是什么。
func TestStorageShowsTotalsAndJobs(t *testing.T) {
	_, _, tt := storageTester(t)
	for _, s := range []string{"已占用", "1.10 GB", "对局截图 1.00 GB", "运行日志 43 MB", "自动清理上限 2 GB", "可继续", "2059 张截图", "502 MB",
		"全选（3）", "培育 2", "日常 1", "扫描及其他 0", "未选择任务"} {
		if !tt.HasText(s) {
			t.Errorf("没有 %q：%q", s, tt.Texts())
		}
	}
	for _, b := range []string{"仅删除截图", "删除任务"} { // 没选时也看得到，点不动
		if a, ok := tt.AccessByRole(ui.RoleButton, b); !ok || !a.Disabled {
			t.Errorf("%s：%v %v", b, ok, a.Disabled)
		}
	}
}

// 勾一局 → 仅删除截图 → 确认框 → 删除：调 storage delete，删完重读。
func TestStorageDeleteShotsAsksFirst(t *testing.T) {
	_, h, tt := storageTester(t)
	pick(t, tt, hajimeRow)
	if !tt.HasText("已选 1 个，共 502 MB，其中截图 498 MB") {
		t.Fatalf("没选上：%q", tt.Texts())
	}
	pick(t, tt, "仅删除截图")
	if !tt.HasText("删除 1 个任务的截图？") || !tt.HasText("此操作无法撤销") || deleteCall(h) != "" {
		t.Fatalf("要先弹确认框：%q", tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "删除"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	tt.Frame()
	if got := deleteCall(h); got != "storage delete --jobs 20261127-222020-b1cd --what shots" {
		t.Errorf("调的是 %q", got)
	}
	if !tt.HasText("已删除，已释放 497 MB") {
		t.Errorf("没说删了多少：%q", tt.Texts())
	}
}

// 批量删除（12-27 用户）：全选 → 删除任务；能续打的写明只删截图，运行中的选不上；取消什么都不删。
func TestStorageBatchDelete(t *testing.T) {
	running := strings.Replace(storageJSON, `"state": "done", "summary": "领日常奖励", "started_at": 1795823000, "ended_at": 1795823400,
   "running": false`, `"state": "running", "summary": "领日常奖励", "started_at": 1795823000, "ended_at": null,
   "running": true`, 1)
	_, h, tt := storageWith(t, running, 880, 640)
	pick(t, tt, "全选（2）")
	if !tt.HasText("已选 2 个，共 504 MB") {
		t.Fatalf("%q", tt.Texts())
	}
	pick(t, tt, "删除任务")
	// 可续打的那局只算截图 1.3 MB：502.4 + 1.3
	if !tt.HasText("删除 2 个任务？") || !tt.HasText("将释放 504 MB") || !tt.HasText("其中 1 局可继续培育，仅删除截图") {
		t.Fatalf("%q", tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "取消"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if deleteCall(h) != "" || !tt.HasText("已选 2 个") {
		t.Fatalf("取消不删、勾选还在：%q %q", deleteCall(h), tt.Texts())
	}
	pick(t, tt, "删除任务")
	_ = plugintest.ClickButton(tt, "删除")
	tt.Frame()
	if got := deleteCall(h); got != "storage delete --jobs 20261127-222020-b1cd,20261127-015201-5608 --what all" {
		t.Errorf("调的是 %q", got)
	}
}

// 任务很多时只有列表滚动：操作栏一直在窗口里，全选包含没画出来的行。
func TestStorageLongListKeepsBarVisible(t *testing.T) {
	var jobs []string
	for i := range 200 {
		jobs = append(jobs, fmt.Sprintf(`{"id": "20261101-%02d%02d00-aaaa", "kind": "hajime", "state": "done", "summary": "第 %d 局", "started_at": 1793500000, "ended_at": 1793500000, "shots": 1000000, "shot_count": 3, "total": 1000000}`, i/60, i%60, i))
	}
	_, _, tt := storageWith(t, `{"home": "C:/hiro", "total": 200000000, "categories": [{"id": "shots", "bytes": 200000000}], "jobs": [`+strings.Join(jobs, ",")+`]}`, 752, 560)
	a, ok := tt.AccessByRole(ui.RoleButton, "删除任务")
	if !ok || a.Bounds.Y+a.Bounds.H > 560 {
		t.Fatalf("操作栏要在窗口里：%v", a.Bounds)
	}
	if tt.HasText("第 199 局") {
		t.Error("列表要自己滚动，不全画出来")
	}
	pick(t, tt, "全选（200）")
	if !tt.HasText("已选 200 个") {
		t.Errorf("%q", tt.Texts())
	}
}

// 保留策略改了就存进 settings.json（Python 端读 shots / daily_shots / log_days / storage_cap）；没改不写。
func TestStoragePrefsSave(t *testing.T) {
	f, _, tt := storageTester(t)
	if tt.HasText("截图保留时间") {
		t.Fatal("策略在另一个分页")
	}
	before := f.s
	pick(t, tt, "保留策略与位置")
	if !reflect.DeepEqual(f.s, before) {
		t.Errorf("没改不写：%+v", f.s)
	}
	pick(t, tt, "出错时保留最后 30 张")
	if !f.s.ErrorShotsOff {
		t.Error("出错留画面没关掉")
	}
	pick(t, tt, "永久") // 第一行：对局截图
	if f.s.Shots != "all" || f.s.DailyShots != "" || tt.HasText("出错时保留最后 30 张") {
		t.Errorf("存的是 %+v", f.s)
	}
}

// CodeRabbit #215：换类型 / 时间：之前勾的清掉，不会被看不见地一起删。
func TestStorageFilterClearsSelection(t *testing.T) {
	_, _, tt := storageTester(t)
	pick(t, tt, hajimeRow)
	pick(t, tt, "日常 1")
	if tt.HasText("已选 1 个") || !tt.HasText("全选（1）") || tt.HasText("2059 张截图") {
		t.Errorf("换了类型还留着之前勾的：%q", tt.Texts())
	}
}

func TestStorageShownFiltersAndSorts(t *testing.T) {
	old, now := 1795000000.0, time.Unix(1795000000, 0).Add(10*24*time.Hour)
	fresh := float64(now.Unix())
	d := &storageData{Jobs: []storageJob{
		{ID: "new", Kind: "hif", EndedAt: &fresh, Total: 1}, {ID: "run", Kind: "hif", StartedAt: old, Running: true, Total: 2},
		{ID: "a", Kind: "hif", EndedAt: &old, Total: 3}, {ID: "b", Kind: "scan-idols", EndedAt: &old, Total: 4},
	}}
	ids := func(st storageState) (out string) {
		rows, _ := st.shown(now, d)
		for _, j := range rows {
			out += j.ID + " "
		}
		return out
	}
	for want, st := range map[string]storageState{"new run a b ": {}, "a b ": {age: 1}, "": {age: 2}, "b ": {kind: 3}, "b a run new ": {sort: 1}} {
		if got := ids(st); got != want {
			t.Errorf("%q，要 %q", got, want)
		}
	}
}

// 「清理 7 天前的截图」：走同一个确认框；没有 7 天前的就不画；不动已经勾的。
func TestStorageCleanOld(t *testing.T) {
	_, h, tt := storageTester(t)
	if tt.HasText("清理 7 天前的截图") {
		t.Fatal("没有 7 天前的任务时不画")
	}
	h.At = time.Unix(1795837757, 0).Add(8 * 24 * time.Hour)
	tt.Frame()
	pick(t, tt, "清理 7 天前的截图（503 MB）")
	if !tt.HasText("删除 3 个任务的截图？") || deleteCall(h) != "" {
		t.Fatalf("%q", tt.Texts())
	}
	_ = plugintest.ClickButton(tt, "删除")
	tt.Frame()
	if got := deleteCall(h); !strings.Contains(got, "--what shots") || strings.Count(got, "20261127-") != 3 {
		t.Errorf("%q", got)
	}
}

func TestOldJobsSkipRunning(t *testing.T) {
	d := &storageData{Jobs: []storageJob{
		{ID: "old", StartedAt: 1795000000, Total: 10, Shots: 8},
		{ID: "text", StartedAt: 1795000000, Total: 2},
		{ID: "run", StartedAt: 1795000000, Total: 10, Shots: 8, Running: true},
	}}
	h := plugintest.New(nil)
	h.At = time.Unix(1795000000, 0).Add(30 * 24 * time.Hour)
	if ids, shots := oldJobs(h, d); strings.Join(ids, ",") != "old" || shots != 8 {
		t.Errorf("%v %d", ids, shots)
	}
}

// 设了 HIRO_PREVIEW_OUT 才画（界面验收用）。
func TestPreviewStorage(t *testing.T) {
	if os.Getenv("HIRO_PREVIEW_OUT") == "" {
		t.Skip("没设 HIRO_PREVIEW_OUT")
	}
	_, h, tt := storageWith(t, strings.Replace(storageJSON, `"total"`, `"free": 52000000000, "total"`, 1), 880, 640)
	h.At = time.Unix(1795837757, 0).Add(8 * 24 * time.Hour)
	tt.Frame()
	pick(t, tt, hajimeRow)
	shoot(t, tt, "storage-clean")
	pick(t, tt, "删除任务")
	shoot(t, tt, "storage-ask")
	_ = plugintest.ClickButton(tt, "取消")
	tt.Frame()
	pick(t, tt, "保留策略与位置")
	shoot(t, tt, "storage-keep")
	_, _, nt := storageWith(t, storageJSON, 360, 760)
	shoot(t, nt, "storage-narrow")
}

// 数据目录可配置（设计稿 2026-12-07-data-dir-setting-design.md 2.2）：「保留策略与位置 → 数据位置 → 更改…」。

type moveFake struct {
	picked   string
	pickErr  error
	moveErr  error
	movedTo  string
	switches int
}

func moveTester(t *testing.T, live string, mf *moveFake) (*plugintest.Host, *ui.Tester) {
	t.Helper()
	f := &fake{s: Settings{Provider: "deepseek", WizardDone: true}, secrets: map[string]string{}, ready: true}
	d := f.deps()
	d.PickFolder = func() (string, error) { return mf.picked, mf.pickErr }
	d.SwitchHome = func(dest string) error {
		mf.switches++
		mf.movedTo = dest
		return mf.moveErr
	}
	p := New(d).Plugin()
	h := plugintest.New(map[string]string{"storage usage": strings.Replace(storageJSON, `"total"`, `"free": 52000000000, "total"`, 1)})
	h.Live = live
	tt := ui.NewTester(plugintest.PageView(p, h, "storage"), 880, 640)
	tt.Frame()
	tt.Frame()
	pick(t, tt, "保留策略与位置")
	return h, tt
}

func TestStorageShowsDataDirAndFreeSpace(t *testing.T) {
	_, tt := moveTester(t, "", &moveFake{})
	for _, s := range []string{"数据位置", "C:/hiro", "磁盘剩余 52.00 GB"} {
		if !tt.HasText(s) {
			t.Errorf("没有 %q", s)
		}
	}
	if a, ok := tt.AccessByRole(ui.RoleButton, "更改数据位置"); !ok || a.Disabled {
		t.Fatal("没有可点的「更改…」")
	}
}

func TestStorageMoveDisabledWhileJobRuns(t *testing.T) {
	_, tt := moveTester(t, "20261207-1", &moveFake{})
	if a, ok := tt.AccessByRole(ui.RoleButton, "更改数据位置"); !ok || !a.Disabled {
		t.Fatal("有任务在跑时要灰掉")
	}
	if !tt.HasText("任务运行中，结束后可更改") {
		t.Fatal("要写为什么不能点")
	}
}

// 12-08 用户定：换数据目录只改路径、不复制。确认卡要讲清楚旧数据留在原处，不再有「搬完删除旧目录」。
func TestStorageSwitchAsksThenSwitches(t *testing.T) {
	mf := &moveFake{picked: "D:/Games/初星助手数据"}
	_, tt := moveTester(t, "", mf)
	if err := plugintest.ClickButton(tt, "更改数据位置"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	tt.Frame()
	if mf.switches != 0 || !tt.HasText("将数据位置改为 D:/Games/初星助手数据？") {
		t.Fatalf("选完文件夹要先问：%q", tt.Texts())
	}
	joined := strings.Join(tt.Texts(), "\n")
	if !strings.Contains(joined, "不会复制") || !strings.Contains(joined, "C:/hiro") || !strings.Contains(joined, "除 src 以外") ||
		!strings.Contains(joined, "已是初星助手的数据") {
		t.Fatalf("要写清楚不复制、旧数据留在哪：%q", joined)
	}
	if _, ok := tt.AccessByRole(ui.RoleCheckBox, "搬完删除旧目录"); ok {
		t.Fatal("不再有删除旧目录的选项")
	}
	if err := plugintest.ClickButton(tt, "更改并重启"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	tt.Frame()
	if mf.switches != 1 || mf.movedTo != "D:/Games/初星助手数据" {
		t.Fatalf("参数不对：%+v", mf)
	}
}

func TestStorageSwitchFailureShowsReason(t *testing.T) {
	mf := &moveFake{picked: "D:/x", moveErr: errors.New("D:/x 写不进去")}
	_, tt := moveTester(t, "", mf)
	_ = plugintest.ClickButton(tt, "更改数据位置")
	tt.Frame()
	tt.Frame()
	if err := plugintest.ClickButton(tt, "更改并重启"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	tt.Frame()
	if !tt.HasText("更改失败") || !tt.HasText("D:/x 写不进去") {
		t.Fatalf("要写原因：%q", tt.Texts())
	}
}

func TestStorageMoveCancelledPickDoesNothing(t *testing.T) {
	mf := &moveFake{picked: ""}
	_, tt := moveTester(t, "", mf)
	_ = plugintest.ClickButton(tt, "更改数据位置")
	tt.Frame()
	tt.Frame()
	if tt.HasText("更改并重启") || mf.switches != 0 {
		t.Fatal("取消选文件夹：什么都不做")
	}
}

// 删除不可恢复：确认框弹出来直接按回车是「取消」，不删。
func TestStorageEnterDoesNotDelete(t *testing.T) {
	_, h, tt := storageTester(t)
	pick(t, tt, "全选（3）")
	pick(t, tt, "删除任务")
	tt.Key(0, ui.KeyEnter)
	tt.Frame()
	if got := deleteCall(h); got != "" || tt.HasText("删除 3 个任务？") {
		t.Errorf("%q %q", got, tt.Texts())
	}
}
