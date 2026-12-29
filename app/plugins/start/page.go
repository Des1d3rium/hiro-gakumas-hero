package start

import (
	"fmt"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
)

// 开局页（12-27 重做）：上面选模式、新培育 / 继续培育、阶段或难度；左边选偶像卡，右边是只对这一局生效的设置；底部钉着这一局是什么和「开始」。
// 页面模式两栏、占满高度（page）；对话右侧的窄面板同样内容竖着排（panel）。

// towerLayers 是偶像之路能选的层数（run start tower --layers）。
var towerLayers = [...]int{1, 3, 5, 10}

// topsLimits 是 TOPS 能选的对局数上限。
var topsLimits = [...]int{1, 3, 5, 10}

// boardHeight 是窄面板里偶像卡网格的高度（页面模式占满剩下的高度）。
const boardHeight = 300

// busy：有任务在跑，已经点了开始、正在准备 / 等确认，或者正在换设备。
func busy(h plugin.Host) bool { return h.LiveJob() != "" || h.Pending() || switching() }

func switching() bool { return common.DeviceSwitching != nil && common.DeviceSwitching() }

// busyReason 是 busy 时写在「开始」旁边的原因；不忙时为空。
func busyReason(h plugin.Host) string {
	switch {
	case h.LiveJob() != "":
		return "任务运行中，结束后可开始"
	case h.Pending():
		return "正在准备任务，请稍候"
	case switching():
		return "正在切换设备，请稍候"
	}
	return ""
}

// sync 每帧先调：读默认值、没选过模式时跟着默认模式、上一次开始的任务跑起来了就把本局设置恢复默认。
func (s *state) sync(h plugin.Host) {
	s.search.load(h)
	if !s.modePicked && s.search.prefs.Mode != "" {
		for i, m := range modes {
			if m.id == s.search.prefs.Mode && m.id != "daily" {
				s.mode = i
			}
		}
	}
	if id := h.LiveJob(); id != "" && s.started != "" {
		if v := h.Job(id); v != nil && v.Job != nil {
			s.settle(v.Job.Kind)
		}
	}
}

// settle：点「开始」的那种任务真的跑过了，本局设置用完恢复默认（取消确认、开局失败时留着）。
func (s *state) settle(kind string) {
	if s.started != "" && s.started == kind {
		s.started = ""
		s.resetRun()
	}
}

// resetRun 把本局设置恢复默认，刷回忆也关掉（不然下一局正常培育会被打成 BAD）。
func (s *state) resetRun() {
	s.search.cur = common.StartPrefs{}
	s.farm, s.farmTarget = false, ""
}

func (s *state) page(c *ui.Context, h plugin.Host, route string) {
	if route == "daily" {
		ui.Column(c).FillWidth().MaxWidth(dailyWidth).Gap(kit.S4).Children(func() { s.dailyPanel(c, h) })
		return
	}
	s.sync(h)
	s.modeRow(c)
	s.entryRow(c, h)
	switch m := modes[s.mode].id; m {
	case "tower", "tops":
		ui.Scroll(c).Key("start-body").Grow(1).Shrink(1).Children(func() {
			ui.Column(c).MaxWidth(dailyWidth).Gap(kit.S4).Children(func() { s.simpleBody(c, h, m) })
		})
	default:
		ui.Row(c).Key("start-body").Grow(1).Shrink(1).Basis(0).Gap(kit.S5).AlignItems(ui.Stretch).Children(func() {
			ui.Column(c).Grow(1).Shrink(1).Basis(0).Children(func() { s.pick.Board(c, h, 0) })
			ui.Scroll(c).Key("start-run").Width(runWidth).Shrink(0).Radius(kit.R12).Border(kit.Hair, kit.Line).Background(kit.CardBg).
				Children(func() { s.runPanel(c, h) })
		})
	}
}

// dailyWidth 是单栏内容（日常、偶像之路、TOPS）的最大宽度；runWidth 是右边「本局设置」的宽度。
const (
	dailyWidth = 880
	runWidth   = 316
)

// panel 是对话右侧窄面板里的开局页。
func (s *state) panel(c *ui.Context, h plugin.Host) {
	s.sync(h)
	ui.Scroll(c).Key("start-narrow").Grow(1).Shrink(1).Gap(kit.S4).Children(func() {
		if common.DeviceControl != nil {
			common.DeviceControl(c, h)
		}
		s.modeRow(c)
		s.entryRow(c, h)
		switch m := modes[s.mode].id; m {
		case "tower", "tops":
			s.simpleBody(c, h, m)
		default:
			s.pick.Board(c, h, boardHeight)
			ui.Column(c).Key("start-run").Radius(kit.R12).Border(kit.Hair, kit.Line).Background(kit.CardBg).Shrink(0).
				Children(func() { s.runPanel(c, h) })
		}
	})
}

func (s *state) modeRow(c *ui.Context) {
	ui.Row(c).Key("start-modes").Gap(kit.S2).Wrap().Shrink(0).Children(func() {
		for i, x := range modes {
			if x.id == "daily" { // 日常有单独一页
				continue
			}
			b := ui.Button(c, x.name).Key("mode-"+x.id).FontSize(kit.FSmall).Padding(kit.S2, kit.S5).Radius(99)
			if i == s.mode {
				b = b.Background(kit.BrandT).TextColor(kit.WarnInk).Border(kit.Hair, kit.Warn)
			} else {
				b = b.Background(kit.CardBg).TextColor(kit.Ink2).Border(kit.Hair, kit.Line)
			}
			if b.Clicked() {
				s.mode, s.modePicked = i, true
			}
		}
	})
}

// entryRow 是模式下面那一行：新开还是继续、阶段 / 难度 / 层数，和一句要注意的事。
func (s *state) entryRow(c *ui.Context, h plugin.Host) {
	m := modes[s.mode]
	ui.Row(c).Key("start-entry-" + m.id).Gap(kit.S3).Wrap().AlignItems(ui.Center).Shrink(0).Children(func() {
		note := ""
		switch m.id {
		case "tops":
			ui.Segmented(c, &s.topsEntry, "新对局", "继续上一局", "接管当前对局")
			note = []string{"请先在游戏内选好偶像和回忆编成，再返回主页", "游戏需停留在同一账号的同一对局",
				"请停留在奖励、选课、商店或突破页面；接管后将跳过商店换卡和强化"}[s.topsEntry]
		case "tower":
			ui.Text(c, "挑战层数").FontSize(kit.FSmall).TextColor(kit.Ink2)
			ui.Segmented(c, &s.layers, "1 层", "3 层", "5 层", "10 层").Label("挑战层数")
			note = "未达三星时使用免费次数重试，每层最多挑战 3 次；3 次均未过关则停止"
		default:
			i := 0
			if s.resume {
				i = 1
			}
			ui.Segmented(c, &i, "新培育", "继续培育")
			s.resume = i == 1
			if m.id == "hif" { // 继续时也要选：后端按选拔 / 本战找上一段记录接着写
				ui.Segmented(c, &s.hifMain, "选拔", "本战")
			}
			if hasDiffs(m.id) && !s.resume {
				s.difficultyChoice(c, m)
			}
			switch {
			case s.resume:
				note = "请选择游戏内当前培育中的偶像卡，选卡与考试出牌均以此为准"
			case m.id == "hif" && s.hifMain == 1:
				note = "消耗 1 份选拔回忆"
			}
		}
		if note != "" {
			kit.Note(c, note)
		}
	})
}

func (s *state) difficultyChoice(c *ui.Context, m mode) {
	diffs := common.Difficulties[m.id]
	cur, names := 0, make([]string, len(diffs))
	for i, d := range diffs {
		names[i] = strings.ToUpper(d)
		if d == s.search.difficulty(m.id) {
			cur = i
		}
	}
	before := cur
	ui.Segmented(c, &cur, names...)
	if cur != before {
		s.search.setDifficulty(m.id, diffs[cur])
	}
}

// simpleBody 是偶像之路、TOPS 的内容（不选偶像卡、没有按场次的考试设置）。
func (s *state) simpleBody(c *ui.Context, h plugin.Host, m string) {
	box := func(body func()) {
		kit.SettingFrame(c).Key("start-box").Children(body)
	}
	if m == "tower" {
		if !s.pick.Ready(c, h, "tower") {
			return
		}
		box(func() {
			ui.Row(c).Key("tower-idols").Gap(kit.S1).Wrap().Padding(kit.S3).Children(func() {
				for _, ch := range s.pick.Characters(h) {
					if common.Avatar(c, "tower-"+ch.Key, ch.Name, ch.Name, ch.Art, "", s.who.Key == ch.Key) {
						s.who = ch
					}
				}
			})
			kit.SettingRow(c, "tower-exam", "考试出牌", "", func() ui.Element {
				ui.Text(c, common.AlgoGNRPA+"，每步约 5 秒").FontSize(kit.FSmall).TextColor(kit.Ink2)
				return ui.Element{}
			})
		})
		return
	}
	if s.topsEntry != 1 {
		s.loadTopsRoutes(h)
	}
	box(func() {
		if s.topsEntry != 1 {
			kit.SettingRow(c, "tops-route", "考试路线", "", func() ui.Element {
				switch len(s.topsRoutes) {
				case 0:
					ui.Text(c, "自动识别").FontSize(kit.FSmall).TextColor(kit.Ink2)
				case 1:
					ui.Text(c, s.topsRoutes[0]).FontSize(kit.FSmall).TextColor(kit.Ink2)
				default:
					return ui.Segmented(c, &s.topsRoute, s.topsRoutes...).Shrink(0)
				}
				return ui.Element{}
			})
		}
		kit.SettingRow(c, "tops-runs", "对局数上限", "达到 1 级时提前结束；继续或接管的对局计入局数", func() ui.Element {
			return ui.Segmented(c, &s.topsRuns, "1 局", "3 局", "5 局", "10 局").Shrink(0)
		})
		kit.SettingSwitch(c, "tops-retry", "未达标时重试", "使用免费次数和再挑战券，不消耗ジュエル", &s.topsRetry, false)
	})
}

// optRow 是「本局设置」里的一行；改过的标「已修改」；dim：不归这里管，名字变浅。
func optRow(c *ui.Context, key, label string, modified, dim bool, control func() ui.Element) {
	ui.Row(c).Key(key).Gap(kit.S3).AlignItems(ui.Center).Padding(kit.S1, kit.S4).Children(func() {
		ink := kit.Ink
		if dim {
			ink = kit.Ink3
		}
		name := ui.Text(c, label).FontSize(kit.FSmall).TextColor(kit.InkOf(ink)).Shrink(1)
		if modified {
			kit.Tag(c, "已修改", kit.BrandInk, kit.BrandT).Shrink(0)
		}
		ui.Spacer(c)
		if e := control(); e.Valid() {
			e.LabelledBy(name)
		}
	})
}

// group 是「本局设置」里的小标题；right 画右边的链接（可空）。
func group(c *ui.Context, title string, right func()) {
	ui.Row(c).Key("group-"+title).AlignItems(ui.Center).Padding(kit.S2, kit.S4).Background(kit.Surface2).Children(func() {
		ui.Text(c, title).FontSize(kit.FNote).FontWeight(600).TextColor(kit.Ink2)
		ui.Spacer(c)
		if right != nil {
			right()
		}
	})
}

func link(c *ui.Context, key, label string) bool { return kit.Ghost(c.Key(key), label).Clicked() }

func optNote(c *ui.Context, text string) {
	ui.Column(c).Padding(0, kit.S4, kit.S2, kit.S4).Children(func() { kit.Note(c, text) })
}

func (s *state) runPanel(c *ui.Context, h plugin.Host) {
	m, ss := modes[s.mode].id, &s.search
	finals := m == "hif" && s.hifMain == 1
	groups := s.groups()
	ui.Row(c).Key("run-head").Gap(kit.S1).AlignItems(ui.Center).Padding(kit.S3, kit.S4).Children(func() {
		ui.Text(c, "本局设置").FontSize(kit.FBody).FontWeight(650).TextColor(kit.Ink)
		ui.Spacer(c)
		if s.modified(groups) && link(c, "run-reset", "恢复默认") {
			s.resetRun()
		}
		if link(c, "run-defaults", "默认设置 ›") {
			h.OpenPanel("settings", "start")
		}
	})
	if !s.resume {
		group(c, "培育", nil)
		sw := func(key, label string, cur **bool, def *bool) {
			optRow(c, key, label, changed(*cur, def), false, func() ui.Element {
				v := flag(*cur, def)
				before := v
				e := ui.Switch(c, &v).Shrink(0)
				if v != before {
					setFlag(cur, def, v)
				}
				return e
			})
		}
		sw("boost", "使用双倍券", &ss.cur.Boost, ss.prefs.Boost)
		if finals && ss.useBoost() {
			optNote(c, boostFinalsNote)
		}
		if m == "hif" && !finals {
			sw("then-main", thenMainLabel, &ss.cur.ThenMain, ss.prefs.ThenMain)
		}
		sw("event", eventLabel, &ss.cur.Event, ss.prefs.Event)
		if ss.useEvent() {
			note := eventMissingNote
			if finals {
				note = eventFinalsNote
			}
			optNote(c, note)
		}
	}
	s.examRows(c, h, m, groups)
	if m == "hajime" {
		s.farmBox(c)
	}
	scope := "以上设置仅对本局生效"
	if s.resume { // 开局时改过的不会带过来
		scope = "以上设置仅对本次继续生效，不沿用开局时的更改"
	}
	ui.Column(c).Padding(kit.S3, kit.S4, kit.S4, kit.S4).Children(func() { kit.Note(c, scope) })
	if s.timesShown() {
		group(c, "编成与连跑", nil)
		ui.Column(c).Gap(kit.S2).Padding(kit.S2, kit.S4, kit.S4, kit.S4).Children(func() {
			if s.formSetShown() {
				s.drawFormSet(c, h)
			}
			s.drawTimes(c, h)
			kit.Note(c, "编成按偶像卡和模式保存，局数按模式保存。")
		})
	}
}

// examRows 是「考试出牌」：每场直接写实际用的算法名。独立考试引擎接管的场次灰掉，练习课照样能选。
func (s *state) examRows(c *ui.Context, h plugin.Host, m string, groups []string) {
	ss, cfg := &s.search, common.Exam()
	group(c, "考试出牌", func() {
		if link(c, "run-algos", "算法对比 ›") {
			h.OpenPanel("settings", "exam")
		}
	})
	if cfg.Engine {
		how := "普通搜索出牌（未启用种子反推）"
		if cfg.Seedlock {
			how = "种子反推搜索出牌"
		}
		except := ""
		if m == "hajime" {
			except = "（练习课除外）"
		}
		ui.Column(c).Padding(kit.S3).Children(func() {
			kit.Callout(c, "engine-takes", kit.CalloutBlue, "已由独立考试引擎接管", "考试按"+how+"，以下选择不生效"+except+"。", false,
				kit.Act{Label: "引擎设置", Do: func() { h.OpenPanel("settings", "engine") }})
		})
	} else {
		ui.Column(c).Padding(kit.S2, kit.S4, 0, kit.S4).Children(func() { kit.RichNote(c, cfg.Hint(m)) })
	}
	fast, search := cfg.Algos(m)
	for _, g := range groups {
		for _, r := range common.ExamRounds[g] {
			on := ss.on(g, r)
			taken := cfg.Takes(r.Key)
			optRow(c, "exam-search-"+g+"-"+r.Key, r.Name, !taken && on != ss.prefs.Search(g, r), taken, func() ui.Element {
				i := 0
				if on {
					i = 1
				}
				e := ui.Segmented(c, &i, fast, search).Shrink(0).Disabled(taken)
				if !taken && (i == 1) != on {
					ss.set(g, r.Key, i == 1)
				}
				return e
			})
		}
	}
}

func (s *state) farmBox(c *ui.Context) {
	open := s.farmOpen || s.farm // 开着时要填转写目标：一直展开
	ui.Column(c).Key("farm").Padding(kit.S3, kit.S4, 0, kit.S4).Children(func() {
		kit.Disclosure(c, "farm-more", "刷回忆", "实验功能", &open, func() {
			ui.Column(c).Gap(kit.S2).Children(func() {
				ui.Row(c).Key("farm-bad").Gap(kit.S3).AlignItems(ui.Center).Children(func() {
					name := ui.Text(c, "以 BAD、B 评价完成培育").FontSize(kit.FSmall).TextColor(kit.Ink).Shrink(1)
					ui.Spacer(c)
					ui.Switch(c, &s.farm).Shrink(0).LabelledBy(name)
				})
				if s.farm {
					ui.TextInput(c.Key("farm-target"), &s.farmTarget).Label("转写目标").Placeholder("转写目标，例如：輝くキミへ").FontSize(kit.FSmall).FillWidth()
					kit.Note(c, "填写技能卡名或编号，多张以逗号分隔。请先在游戏内选择租借回忆并点击「開始する」，再以「继续培育」开始。")
				}
			})
		})
	})
	s.farmOpen = open
}

// modified：这一页上看得到的设置里有没有和默认不同的。
func (s *state) modified(groups []string) bool {
	ss, m := &s.search, modes[s.mode].id
	if m == "hajime" && s.farm {
		return true
	}
	for _, g := range groups {
		for _, r := range common.ExamRounds[g] {
			if ss.on(g, r) != ss.prefs.Search(g, r) {
				return true
			}
		}
	}
	return !s.resume && (changed(ss.cur.Boost, ss.prefs.Boost) || changed(ss.cur.Event, ss.prefs.Event) ||
		(m == "hif" && s.hifMain == 0 && changed(ss.cur.ThenMain, ss.prefs.ThenMain)) ||
		ss.difficulty(m) != ss.defaults().difficulty(m))
}

// groups 是这一局的考试场次组：H.I.F 继续培育、或选拔通过后继续本战时，选拔、本战两组都列。
func (s *state) groups() []string {
	m := modes[s.mode].id
	return examGroups(m, s.hifMain, s.resume || (m == "hif" && s.hifMain == 0 && s.search.useThenMain()))
}

// headline 是底部那一行写的这一局：标题和副行。
func (s *state) headline() (string, string) {
	m, ss := modes[s.mode], &s.search
	title := m.name
	var sub []string
	switch m.id {
	case "tops":
		title = fmt.Sprintf("TOPS · 最多 %d 局", topsLimits[s.topsRuns])
	case "tower":
		title += " · " + s.who.Name
		sub = append(sub, fmt.Sprintf("%d 层", towerLayers[s.layers]))
	default:
		switch {
		case s.resume:
			title = "继续培育 " + m.name
		case m.id == "hif":
			title += []string{" 选拔", " 本战"}[s.hifMain]
		default:
			title += " " + strings.ToUpper(ss.difficulty(m.id))
		}
		title += " · " + s.pick.Chosen.Name
		if m.id == "hajime" && s.farm {
			sub = append(sub, "刷回忆（BAD、B 评价）")
		}
		if !s.resume {
			if a, _ := s.timesArgs(); len(a) > 0 {
				title = "连跑 " + a[1] + " 局 · " + title
			}
			sub = append(sub, ss.boostLabel())
			if ss.useEvent() {
				sub = append(sub, eventLabel)
			}
			if m.id == "hif" && s.hifMain == 0 && ss.useThenMain() {
				sub = append(sub, "继续本战")
			}
		}
		if t := examText(m.id, s.groups(), ss.on); t != "" {
			sub = append(sub, "考试："+t)
		}
	}
	if common.DeviceName != nil {
		if d := common.DeviceName(); d != "" {
			sub = append(sub, d)
		}
	}
	return title, strings.Join(sub, " · ")
}

// startBar 是开局页底部钉住的那一行：这一局是什么（或为什么开始不了）+「开始」。
func (s *state) startBar(c *ui.Context, h plugin.Host) {
	s.sync(h)
	args, label := s.args()
	reason := busyReason(h)
	if reason == "" && args == nil {
		reason = label
	}
	ui.Row(c).Gap(kit.S4).AlignItems(ui.Center).Children(func() {
		if reason != "" {
			ui.Text(c, reason).FontSize(kit.FSmall).TextColor(kit.Ink2).Grow(1).Shrink(1).Wrap()
		} else {
			title, sub := s.headline()
			art := ""
			switch modes[s.mode].id {
			case "tops":
			case "tower":
				art = s.who.Art
			default:
				art = s.pick.ChosenArt(h)
			}
			if art != "" {
				kit.Thumb(c, art, 38, 38, kit.R8)
			}
			ui.Column(c).Grow(1).Shrink(1).Basis(0).Children(func() {
				ui.Text(c, title).FontSize(kit.FBody).FontWeight(600).TextColor(kit.Ink).MaxLines(1).Ellipsis("…").Tooltip(title)
				if sub != "" {
					ui.Text(c, sub).FontSize(kit.FNote).TextColor(kit.Ink3).MaxLines(2).Ellipsis("…").Tooltip(sub)
				}
			})
		}
		if kit.PrimaryOff(c, "开始", reason != "").Clicked() && reason == "" {
			s.started = modes[s.mode].id
			h.RunArgs(label, args)
		}
	})
}
