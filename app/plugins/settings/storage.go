package settings

// 「存储空间」页（12-27 用户定稿，原型 reports/ui-prototype）：「清理」看占用、按任务批量删除（列表单独滚动，操作栏始终可见）；
// 「保留策略与位置」定保存什么、放在哪。数据和删除都走工具层 hiro storage …。

import (
	"cmp"
	"context"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/labels"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

type storageCat struct {
	ID    string `json:"id"`
	Bytes int64  `json:"bytes"`
}

type storageJob struct {
	ID        string   `json:"id"`
	Kind      string   `json:"kind"`
	State     string   `json:"state"`
	Summary   string   `json:"summary"`
	StartedAt float64  `json:"started_at"`
	EndedAt   *float64 `json:"ended_at"`
	Running   bool     `json:"running"`
	Resumable bool     `json:"resumable"`
	Shots     int64    `json:"shots"`
	ShotCount int      `json:"shot_count"`
	Record    int64    `json:"record"`
	Review    int64    `json:"review"`
	Total     int64    `json:"total"`
}

type storageData struct {
	Home       string       `json:"home"`
	Free       int64        `json:"free"` // 数据目录所在盘还剩多少（0 = 读不到）
	Total      int64        `json:"total"`
	Categories []storageCat `json:"categories"`
	Jobs       []storageJob `json:"jobs"`
}

// storageState 是存储空间页的状态（S 里一份）。
type storageState struct {
	data    *storageData
	loading bool
	err     string
	sel     map[string]bool
	tab     int // 0 清理 / 1 保留策略与位置
	kind    int // storageKinds 的序号
	age     int // storageAges 的序号
	sort    int // 0 按时间 / 1 按大小
	list    ui.ListState
	ask     string   // "shots" / "all"：确认框问的是哪种
	askIDs  []string // 确认框问的是哪些任务
	askOpen bool
	busy    bool
	note    string
	saveErr string // 「保存什么」没存上的原因
	live    string // 上次画的时候在跑的任务：变了（任务开始 / 结束）就重读占用
	stale   bool   // 读占用的途中任务开始 / 结束了：这次读回来的作废，再读一次（CodeRabbit #215）
	// 换数据目录（设计 2026-12-07 2.2，12-08 改为只改路径）：movePick 是选好的新位置（非空 = 确认卡开着）
	movePick string
	moveBusy bool
	moveErr  string
}

// storageCats 是每类的名字和颜色（颜色取 kit 的色板，只做色块不写字）。
var storageCats = map[string]struct {
	name  string
	color ui.Color
}{
	"shots":  {"对局截图", kit.Brand},
	"logs":   {"运行日志", kit.Vi},
	"cache":  {"缓存", kit.Blue},
	"review": {"复盘页", kit.Vo},
	"record": {"对局记录", kit.Good},
	"other":  {"资料库与设置", kit.LineStr},
}

func (d *storageData) cat(id string) int64 {
	for _, x := range d.Categories {
		if x.ID == id {
			return x.Bytes
		}
	}
	return 0
}

// SizeText 是字节数的白话（GB 两位小数，MB 取整，小的写 KB）。
func SizeText(b int64) string {
	switch {
	case b >= 1_000_000_000:
		return fmt.Sprintf("%.2f GB", float64(b)/1e9)
	case b >= 10_000_000:
		return fmt.Sprintf("%d MB", (b+500_000)/1_000_000)
	case b >= 100_000:
		return fmt.Sprintf("%.1f MB", float64(b)/1e6)
	case b > 0:
		return fmt.Sprintf("%d KB", (b+999)/1000)
	}
	return "—"
}

// jobWhen 是任务编号里的时间（20261127-222020-b1cd → 11-27 22:20）。
func jobWhen(id string) string {
	if t, err := time.ParseInLocation("20060102-150405", id[:min(15, len(id))], time.Local); err == nil {
		return t.Format("01-02 15:04")
	}
	return id
}

var storageKinds = []string{"全部", "培育", "日常", "扫描及其他"}

// storageAges 是时间筛选：结束了多少天以上（0 = 不限）。
var (
	storageAges     = []int{0, 7, 30}
	storageAgeNames = []string{"全部时间", "7 天前", "30 天前"}
)

func kindGroup(kind string) int {
	switch {
	case labels.Plays(kind):
		return 1
	case kind == "daily":
		return 2
	}
	return 3
}

func (s *S) loadStorage(h plugin.Host) {
	st := &s.storage
	if st.loading {
		return
	}
	st.loading = true
	h.Go(func() func() {
		var d storageData
		err := h.Call(context.Background(), []string{"storage", "usage"}).Decode(&d)
		return func() {
			st.loading = false
			if st.stale {
				st.stale, st.data = false, nil
				return
			}
			if err != nil {
				st.err = err.Error()
				return
			}
			st.err, st.data = "", &d
		}
	})
}

func (s *S) storageRun(h plugin.Host, args []string, done string) {
	st := &s.storage
	st.busy = true
	h.Go(func() func() {
		var r struct {
			Freed      int64    `json:"freed"`
			KeptRecord []string `json:"kept_record"`
			Skipped    []string `json:"skipped"`
			Partial    []string `json:"partial"`
		}
		err := h.Call(context.Background(), args).Decode(&r)
		return func() {
			st.busy = false
			if err != nil {
				st.note = "删除失败：" + err.Error()
			} else {
				st.note = done + "，已释放 " + SizeText(r.Freed)
				if len(r.KeptRecord) > 0 {
					st.note += fmt.Sprintf("；%d 局可继续培育，仅删除了截图", len(r.KeptRecord))
				}
				if len(r.Skipped) > 0 {
					st.note += fmt.Sprintf("；%d 个任务运行中或已不存在，未处理", len(r.Skipped))
				}
				if len(r.Partial) > 0 {
					st.note += fmt.Sprintf("；%d 个任务有文件无法删除（可能正被其他程序占用），请关闭后重试", len(r.Partial))
				}
			}
			st.sel = map[string]bool{}
			st.data = nil
			s.loadStorage(h)
		}
	})
}

// storagePanel 是「存储空间」那一页。
func (s *S) storagePanel(c *ui.Context, h plugin.Host) {
	st := &s.storage
	if st.sel == nil {
		st.sel = map[string]bool{}
	}
	if live := h.LiveJob(); live != st.live { // 任务开始 / 结束：占用和「在跑」都变了，重读
		st.live = live
		if st.loading {
			st.stale = true
		} else {
			st.data = nil
		}
	}
	if st.data == nil && st.err == "" {
		s.loadStorage(h)
	}
	ui.Row(c).Key("storage-tabs").AlignItems(ui.Center).Shrink(0).Children(func() {
		kit.Tabs(c, "storage-tab", &st.tab, "清理", "保留策略与位置")
		ui.Spacer(c)
		if kit.Ghost(c.Key("storage-reload"), "刷新").Disabled(st.loading).Clicked() {
			st.data, st.err = nil, ""
		}
	})
	if st.tab == 1 { // 读不到占用时照样能改设置
		ui.Scroll(c).Key("storage-keep").Grow(1).Shrink(1).Basis(0).Gap(kit.S4).Children(func() {
			s.storagePrefs(c)
			s.storageHome(c, h)
			kit.Note(c, "截图设置自下一个任务起生效。")
		})
		return
	}
	if st.err != "" {
		kit.Callout(c, "storage-err", kit.CalloutBad, "无法读取占用", st.err, false, kit.Act{Label: "重试", Do: func() { st.err = "" }})
		return
	}
	if st.data == nil {
		kit.Loading(c, "正在统计占用…")
		return
	}
	s.storageTotals(c, h, st.data)
	s.storageJobs(c, h, st.data)
	s.storageAsk(c, h, st.data)
}

// storageHome 是「数据位置」：在哪、所在盘还剩多少、更改…（选文件夹 → 确认卡 → 记下新位置、重启；不复制数据）。
func (s *S) storageHome(c *ui.Context, h plugin.Host) {
	st, d := &s.storage, s.storage.data
	if d == nil {
		return
	}
	can := s.d.SwitchHome != nil && s.d.PickFolder != nil
	live := h.LiveJob() != "" || h.Pending()
	note := ""
	if d.Free > 0 {
		note = "磁盘剩余 " + SizeText(d.Free)
	}
	if can && live {
		note = strings.TrimPrefix(note+" · 任务运行中，结束后可更改", " · ")
	}
	kit.SettingBox(c, "box-home", "数据位置", func() {
		kit.SettingRow(c, "storage-home", d.Home, note, func() ui.Element {
			if can && kit.Secondary(c, "更改…").Key("storage-move").Label("更改数据位置").Shrink(0).Disabled(live || st.moveBusy || st.movePick != "").Clicked() {
				st.moveErr = ""
				h.Go(func() func() {
					dir, err := s.d.PickFolder()
					return func() {
						if err != nil {
							st.moveErr = err.Error()
							return
						}
						st.movePick = dir
					}
				})
			}
			return ui.Element{}
		})
	})
	if st.moveErr != "" {
		kit.Callout(c, "storage-move-err", kit.CalloutBad, "更改失败", st.moveErr, false, kit.Act{Label: "关闭", Do: func() { st.moveErr = "" }})
	}
	if st.movePick == "" {
		return
	}
	kit.Card(c).Key("storage-move-ask").Children(func() {
		ui.Column(c).Gap(kit.S2).Children(func() {
			ui.Text(c, "将数据位置改为 "+st.movePick+"？").FontSize(kit.FSmall).FontWeight(650).TextColor(kit.Ink).Wrap()
			ui.Text(c, "仅更改位置，不会复制现有数据：资料库、对局记录和设置仍保留在 "+d.Home+"。"+
				"如需沿用现有数据，请先关闭初星助手，将原文件夹中除 src 以外的内容复制到新文件夹，再选择该文件夹。src 是运行环境，更换位置后需重新准备。"+
				"选择空文件夹时，重启后需重新准备运行环境并重新设置。"+
				"所选文件夹已是初星助手的数据时直接使用；含有其他内容时，将使用其中的「初星助手数据」子文件夹。").FontSize(kit.FNote).TextColor(kit.Ink2).Wrap()
			ui.Row(c).Gap(kit.S2).Children(func() {
				if kit.Primary(c, "更改并重启").Key("storage-move-go").Disabled(st.moveBusy || live).Clicked() {
					dest := st.movePick
					st.moveBusy = true
					h.Go(func() func() {
						err := s.d.SwitchHome(dest)
						return func() {
							st.moveBusy = false
							if err != nil {
								st.moveErr, st.movePick = err.Error(), ""
							}
						}
					})
				}
				if kit.Ghost(c.Key("storage-move-cancel"), "取消").Disabled(st.moveBusy).Clicked() {
					st.movePick = ""
				}
			})
		})
	})
}

// jobEnd 是任务什么时候结束的（没记结束时间的按开始时间）。
func jobEnd(j storageJob) float64 {
	if j.EndedAt != nil {
		return *j.EndedAt
	}
	return j.StartedAt
}

// oldJobs 是 7 天前结束、不在跑、还有截图或复盘页的任务；shots 是能释放多少。
func oldJobs(h plugin.Host, d *storageData) (ids []string, shots int64) {
	cut := float64(h.Now().Add(-7 * 24 * time.Hour).Unix())
	for _, j := range d.Jobs {
		if n := j.Shots + j.Review; !j.Running && jobEnd(j) < cut && n > 0 {
			ids = append(ids, j.ID)
			shots += n
		}
	}
	return ids, shots
}

func (s *S) storageTotals(c *ui.Context, h plugin.Host, d *storageData) {
	st := &s.storage
	ui.Column(c).Key("storage-total").Radius(kit.R12).Border(kit.Hair, kit.Line).Background(kit.CardBg).Padding(kit.S4).Gap(kit.S3).Shrink(0).Children(func() {
		ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Wrap().Children(func() {
			ui.Text(c, "已占用").FontSize(kit.FSmall).TextColor(kit.Ink2)
			ui.Text(c, SizeText(d.Total)).FontSize(kit.FTitle).FontWeight(700).TextColor(kit.Ink)
			note := "自动清理上限 " + capNames[choiceIndex(s.d.Settings().StorageCap, capVals, 1)]
			if d.Free > 0 {
				note += " · 磁盘剩余 " + SizeText(d.Free)
			}
			kit.Note(c, note)
			ui.Spacer(c)
			cache := d.cat("cache")
			if kit.Secondary(c, "清除缓存（"+SizeText(cache)+"）").Key("storage-clear-cache").Disabled(st.busy || cache == 0 || h.LiveJob() != "").Clicked() {
				s.storageRun(h, []string{"storage", "clear-cache"}, "已清除缓存")
			}
			if ids, shots := oldJobs(h, d); shots > 0 {
				if kit.Primary(c, "清理 7 天前的截图（"+SizeText(shots)+"）").Key("storage-clean-old").Disabled(st.busy).Clicked() && !st.busy {
					st.ask, st.askIDs, st.askOpen = "shots", ids, true
				}
			}
		})
		if d.Total <= 0 {
			return
		}
		ui.Row(c).Key("storage-usage").Height(kit.S4).Radius(kit.R8).Clip().Background(kit.Surface2).Label("各类内容占的比例").Children(func() {
			for _, x := range d.Categories {
				if x.Bytes*400 < d.Total { // 不到 0.25% 的不画（画出来也看不见）
					continue
				}
				// FillHeight：不撑满时色块高度是 0，条上看不到彩色分段（#275 复核）
				ui.Box(c).Key("bar-" + x.ID).Grow(float32(x.Bytes) / float32(d.Total)).Basis(0).FillHeight().Background(storageCats[x.ID].color)
			}
		})
		ui.Row(c).Key("storage-legend").GapX(kit.S5).GapY(kit.S1).Wrap().Children(func() {
			for _, x := range d.Categories {
				if x.Bytes <= 0 {
					continue
				}
				ui.Row(c).Key("cat-" + x.ID).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
					ui.Box(c).Width(kit.S3).Height(kit.S3).Radius(kit.S0).Background(storageCats[x.ID].color)
					ui.Text(c, storageCats[x.ID].name+" "+SizeText(x.Bytes)).FontSize(kit.FNote).TextColor(kit.Ink2)
				})
			}
		})
	})
}

var (
	shotVals  = []string{"", "7d", "all"} // 空 = 不保留（缺省）；存着 "off" 的也按它显示
	shotNames = []string{"不保留", "7 天", "永久"}
	logVals   = []string{"7", "", "0"}
	logNames  = []string{"7 天", "30 天", "永久保留"}
	capVals   = []string{"1", "", "5", "10", "20", "0"}
	capNames  = []string{"1 GB", "2 GB", "5 GB", "10 GB", "20 GB", "不自动清理"}
)

func choiceIndex(v string, choices []string, def int) int {
	for i, x := range choices {
		if x == v {
			return i
		}
	}
	return def
}

// storagePrefs 是保留策略。截图的只影响之后开的任务；日志天数和占用上限在每个任务结束时、开服务时按新的清理。
func (s *S) storagePrefs(c *ui.Context) {
	st, changed := s.d.Settings(), false
	kit.SettingBox(c, "box-shots", "截图保留时间", func() {
		changed = choose(c, "shots", "对局截图", "用于复盘。「初」每局约 400–500 MB", &st.Shots, 0, shotVals, shotNames) || changed
		changed = choose(c, "daily-shots", "日常截图", "", &st.DailyShots, 0, shotVals, shotNames) || changed
		if choiceIndex(st.Shots, shotVals, 0) == 0 {
			changed = offSwitch(c, "error-shots", "出错时保留最后 30 张", "用于排查问题，约 8 MB", &st.ErrorShotsOff, true) || changed
		}
	})
	kit.SettingBox(c, "box-cap", "自动清理", func() {
		changed = dropdown(c, "storage-cap", "占用上限", "超出后从最早的任务开始删除截图，对局记录保留", &st.StorageCap, 1, capVals, capNames) || changed
		note := ""
		if d := s.storage.data; d != nil {
			note = "当前占用 " + SizeText(d.cat("logs"))
		}
		changed = dropdown(c, "log-days", "运行日志保留时间", note, &st.LogDays, 1, logVals, logNames) || changed
	})
	if changed {
		s.storage.saveErr = ""
		if err := s.d.Save(st, ""); err != nil {
			s.storage.saveErr = err.Error()
		}
	}
	if e := s.storage.saveErr; e != "" {
		ui.Text(c, "设置保存失败："+e).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
	}
}

// storageShown 是按类型、时间筛完、排好序的任务；counts 是当前时间范围里每种类型各多少。
func (st *storageState) shown(now time.Time, d *storageData) (rows []storageJob, counts []int) {
	counts = make([]int, len(storageKinds))
	days := storageAges[st.age]
	cut := float64(now.Add(-time.Duration(days) * 24 * time.Hour).Unix())
	for _, j := range d.Jobs { // 工具层给的就是新的在前
		if days > 0 && (j.Running || jobEnd(j) >= cut) {
			continue
		}
		g := kindGroup(j.Kind)
		counts[0]++
		counts[g]++
		if st.kind == 0 || st.kind == g {
			rows = append(rows, j)
		}
	}
	if st.sort == 1 {
		sort.SliceStable(rows, func(a, b int) bool { return rows[a].Total > rows[b].Total })
	}
	return rows, counts
}

// storageJobs 是任务列表：筛选、只滚动列表本身、操作栏钉在框底。
func (s *S) storageJobs(c *ui.Context, h plugin.Host, d *storageData) {
	st := &s.storage
	rows, counts := st.shown(h.Now(), d)
	ui.Column(c).Key("storage-jobs").Grow(1).Shrink(1).Basis(0).Radius(kit.R12).Border(kit.Hair, kit.Line).Background(kit.CardBg).Clip().Children(func() {
		s.storageFilter(c, rows, counts)
		ui.Box(c).Key("storage-line").Height(kit.Hair).Background(kit.Line).Shrink(0)
		if len(rows) == 0 {
			ui.Column(c).Key("storage-none").Grow(1).Padding(kit.S4).Children(func() { kit.Note(c, "没有符合条件的任务。") })
		} else {
			st.list.Key = func(i int) any { return rows[i].ID }
			ui.List(c.Key("storage-rows"), &st.list, len(rows), func(i int) { s.storageRow(c, rows[i]) }).
				Label("任务列表").Grow(1).Shrink(1).Basis(0).KeepScrollbars(true)
		}
		s.storageBar(c, d)
	})
}

func (s *S) storageFilter(c *ui.Context, rows []storageJob, counts []int) {
	st := &s.storage
	can, on := 0, 0 // 运行中的不能选
	for _, j := range rows {
		if !j.Running {
			can++
			if st.sel[j.ID] {
				on++
			}
		}
	}
	ui.Row(c).Key("storage-filter").Gap(kit.S3).AlignItems(ui.Center).Wrap().Padding(kit.S3, kit.S4).Shrink(0).Children(func() {
		all := ui.CheckOff
		switch {
		case can > 0 && on == can:
			all = ui.CheckOn
		case on > 0:
			all = ui.CheckMixed
		}
		if ui.CheckboxState(c, &all, fmt.Sprintf("全选（%d）", can)).Disabled(can == 0).Changed() {
			st.sel = map[string]bool{}
			for _, j := range rows {
				if all == ui.CheckOn && !j.Running {
					st.sel[j.ID] = true
				}
			}
		}
		ui.Spacer(c)
		kind, age := st.kind, st.age
		names := make([]string, len(storageKinds))
		for i, n := range storageKinds {
			names[i] = fmt.Sprintf("%s %d", n, counts[i])
		}
		ui.Segmented(c, &st.kind, names...).Label("类型")
		kit.Choice(c, &st.age, storageAgeNames).Label("时间")
		kit.Choice(c, &st.sort, []string{"按时间排序", "按大小排序"}).Label("排序")
		if st.kind != kind || st.age != age {
			// 换了筛选：清掉之前勾的，不然看不见的任务也会被一起删（CodeRabbit #215）
			st.sel = map[string]bool{}
		}
	})
}

// chosen 是勾着的任务（运行中的不算）。
func (st *storageState) chosen(d *storageData) []storageJob {
	var out []storageJob
	for _, j := range d.Jobs {
		if st.sel[j.ID] && !j.Running {
			out = append(out, j)
		}
	}
	return out
}

func (s *S) storageBar(c *ui.Context, d *storageData) {
	st := &s.storage
	jobs := st.chosen(d)
	ids := make([]string, len(jobs))
	var shots, total int64
	for i, j := range jobs {
		ids[i] = j.ID
		shots += j.Shots + j.Review
		total += j.Total
	}
	text := cmp.Or(st.note, "未选择任务")
	if len(jobs) > 0 {
		text = fmt.Sprintf("已选 **%d** 个，共 %s，其中截图 %s", len(jobs), SizeText(total), SizeText(shots))
	}
	ui.Row(c).Key("storage-bar").Gap(kit.S3).AlignItems(ui.Center).Wrap().Padding(kit.S3, kit.S4).Background(kit.Side).Shrink(0).Children(func() {
		draw := ui.Text // st.note 可能是报错原文，不解析强调
		if len(jobs) > 0 {
			draw = kit.Rich
		}
		draw(c, text).FontSize(kit.FSmall).TextColor(kit.Ink).Grow(1).Shrink(1).Basis(220).Wrap()
		if len(jobs) > 0 && kit.Ghost(c.Key("storage-none-sel"), "取消选择").Clicked() {
			st.sel = map[string]bool{}
		}
		if kit.Secondary(c, "仅删除截图").Key("storage-del-shots").Disabled(shots == 0 || st.busy).Clicked() {
			st.ask, st.askIDs, st.askOpen = "shots", ids, true
		}
		if kit.Secondary(c, "删除任务").Key("storage-del-all").Disabled(len(jobs) == 0 || st.busy).TextColor(kit.BadInk).Clicked() {
			st.ask, st.askIDs, st.askOpen = "all", ids, true
		}
	})
}

// storageAsk 是删除前的确认框；缺省焦点在「取消」，回车不会直接删。
func (s *S) storageAsk(c *ui.Context, h plugin.Host, d *storageData) {
	st := &s.storage
	if !st.askOpen {
		return
	}
	asked := map[string]bool{}
	for _, id := range st.askIDs {
		asked[id] = true
	}
	var free int64
	n, resumable := 0, 0
	for _, j := range d.Jobs {
		if !asked[j.ID] || j.Running {
			continue
		}
		n++
		if st.ask == "all" && !j.Resumable {
			free += j.Total
			continue
		}
		free += j.Shots + j.Review
		if j.Resumable {
			resumable++
		}
	}
	title := fmt.Sprintf("删除 %d 个任务的截图？", n)
	msg := "将释放 " + SizeText(free) + "。分数与决策记录保留，复盘页不再显示画面。"
	if st.ask == "all" {
		title = fmt.Sprintf("删除 %d 个任务？", n)
		msg = "将释放 " + SizeText(free) + "。截图与对局记录均会删除，且不再显示于历史记录。"
		if resumable > 0 {
			msg += fmt.Sprintf("其中 %d 局可继续培育，仅删除截图。", resumable)
		}
	}
	if ui.AlertDialogWith(c, &st.askOpen, title, msg+"此操作无法撤销。", ui.AlertButton{Label: "取消"}, ui.AlertButton{Label: "删除", Destructive: true}) == 1 {
		st.askOpen = false
		s.storageRun(h, []string{"storage", "delete", "--jobs", strings.Join(st.askIDs, ","), "--what", st.ask}, "已删除")
	}
}

// storageRow 是一个任务：整行点了都能勾选。
func (s *S) storageRow(c *ui.Context, j storageJob) {
	st := &s.storage
	title := cmp.Or(labels.Title(j.Summary), labels.Kind(j.Kind))
	on := st.sel[j.ID] && !j.Running
	row := ui.CheckboxBase(c, &on).Label("选中 " + jobWhen(j.ID) + " " + title).Disabled(j.Running).FillWidth().Padding(kit.S2, kit.S4)
	if on {
		row = row.Background(kit.BrandT)
	}
	row.Children(func() {
		ui.Row(c).FillWidth().Gap(kit.S3).AlignItems(ui.Center).Children(func() {
			box := ui.Box(c).Width(18).Height(18).Radius(5).Border(1.5, kit.LineStr).Background(kit.CardBg).Center().Shrink(0)
			if on {
				box = box.Background(kit.Primary_).BorderColor(kit.Primary_) // 和主按钮、向导当前步同色：白 ✓ 过 AA（#264 审查）
			}
			box.Children(func() {
				if on {
					ui.Icon(c, kit.IcCheck).Size(12, 12).TextColor(kit.OnPrim)
				}
			})
			ui.Text(c, jobWhen(j.ID)).FontSize(kit.FNote).TextColor(kit.Ink2).SingleLine().Shrink(0)
			ui.Text(c, title).FontSize(kit.FSmall).FontWeight(600).TextColor(kit.Ink).MaxLines(1).Ellipsis("…").Tooltip(title).Grow(1).Shrink(1).Basis(80)
			switch {
			case j.Running:
				kit.Tag(c, "运行中", kit.WarnInk, kit.BrandT).Shrink(0)
			case j.Resumable:
				kit.Tag(c, "可继续", kit.BlueInk, kit.BlueT).Shrink(0)
			}
			var sub []string
			if sl := labels.StateOf(j.Kind, j.State); sl != "" && !j.Running {
				sub = append(sub, sl)
			}
			if j.ShotCount > 0 {
				sub = append(sub, fmt.Sprintf("%d 张截图", j.ShotCount))
			}
			ui.Text(c, strings.Join(sub, " · ")).FontSize(kit.FNote).TextColor(kit.Ink2).MaxLines(1).Ellipsis("…").Shrink(1)
			ui.Text(c, SizeText(j.Total)).FontSize(kit.FSmall).FontWeight(600).TextColor(kit.Ink).SingleLine().Shrink(0).MinWidth(64).TextAlign(ui.End)
		})
	})
	if on != (st.sel[j.ID] && !j.Running) {
		st.sel[j.ID] = on
	}
}
