package settings

import (
	"strconv"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
)

// 设置页的几栏（12-27 用户定稿，原型 reports/ui-prototype）：每项一行，标题说做什么、说明只写影响和代价。

const (
	tabGeneral = iota
	tabStart
	tabProduce
	tabModel
	tabGame
	tabEnv
)

var tabNames = []string{"常规", "开局默认", "培育", "AI 模型", "游戏与账号", "运行环境"}

// tabRoutes 是 OpenPanel("settings", route) 的 route 去哪一栏；exam / engine 还会滚到「开局默认」里对应的一节。
var tabRoutes = map[string]int{"general": tabGeneral, "start": tabStart, "exam": tabStart, "engine": tabStart, "produce": tabProduce,
	"model": tabModel, "game": tabGame, "env": tabEnv}

func (s *S) panel(c *ui.Context, h plugin.Host, route string) {
	if route == "storage" {
		s.storagePanel(c, h)
		return
	}
	if route != s.lastRoute {
		s.lastRoute = route
		if t, ok := tabRoutes[route]; ok {
			s.tab, s.scrollTo = t, ""
			if route == "exam" || route == "engine" {
				s.scrollTo = route
				s.examMore = s.examMore || route == "engine"
			}
		}
	}
	if kit.Tabs(c, "settings-tab", &s.tab, tabNames...) {
		s.scrollTo = ""
	}
	if s.tab != tabEnv {
		s.data.seen = false    // 下次打开运行环境页再查一次游戏数据
		s.reinstallAsk = false // 切走「运行环境」分页：等确认的重装提示收起（#272 复审）
	}
	switch s.tab {
	case tabGeneral:
		s.generalTab(c)
	case tabStart:
		s.startTab(c, h)
	case tabProduce:
		s.produceTab(c)
	case tabModel:
		kit.Note(c, "未配置 AI 模型时，不影响其他页面的功能。")
		s.modelSection(c, h)
		s.aiUseBox(c)
	case tabGame:
		s.deviceSelection(c, h)
		ui.Text(c, "游戏连接").FontSize(kit.FLead).FontWeight(650).TextColor(kit.Ink)
		s.deviceLine(c, h)
		if kit.Secondary(c, "检测连接").Key("probe").AlignSelf(ui.Start).Disabled(s.probing || h.LiveJob() != "").Clicked() {
			s.Probe(h)
		}
		ui.Text(c, "断线自动登录（可选）").FontSize(kit.FLead).FontWeight(650).TextColor(kit.Ink).Padding(kit.S3, 0, 0, 0)
		s.secretsSection(c, h)
		if s.d.StationPanel != nil {
			s.d.StationPanel(c, h)
		}
	case tabEnv:
		s.envTab(c, h)
	}
}

// edit 是改一份设置：body 里改 st，返回有没有改；改了就存。
func (s *S) edit(body func(st *Settings) bool) {
	st := s.d.Settings()
	if body(&st) {
		_ = s.d.Save(st, "")
	}
}

// choose 是一行分段按钮，值存成 vals 里的字符串；vals[def] 是缺省值，没存过（空串）时显示它、不点就不写。
func choose(c *ui.Context, key, title, note string, v *string, def int, vals, labels []string) bool {
	return pickOne(c, key, title, note, v, def, vals, func(i *int) ui.Element { return ui.Segmented(c, i, labels...).Shrink(0) })
}

// dropdown 同 choose，控件是下拉。
func dropdown(c *ui.Context, key, title, note string, v *string, def int, vals, labels []string) bool {
	return pickOne(c, key, title, note, v, def, vals, func(i *int) ui.Element { return kit.Choice(c, i, labels) })
}

func pickOne(c *ui.Context, key, title, note string, v *string, def int, vals []string, control func(i *int) ui.Element) bool {
	shown := choiceIndex(*v, vals, def)
	i := shown
	kit.SettingRow(c, key, title, note, func() ui.Element { return control(&i) })
	if i == shown {
		return false
	}
	*v = vals[i]
	return true
}

// offSwitch 是「缺省开、关了才记 true」的那种开关：off 是存着的值。
func offSwitch(c *ui.Context, key, title, note string, off *bool, need bool) bool {
	on := !*off
	changed := needSwitch(c, key, title, note, &on, need)
	*off = !on
	return changed
}

// needSwitch 是要靠别的开关才起作用的开关：need 为假时显示成关、点不动，存着的值不动。
func needSwitch(c *ui.Context, key, title, note string, v *bool, need bool) bool {
	if !need {
		shown := false
		kit.SettingSwitch(c, key, title, note, &shown, true)
		return false
	}
	return kit.SettingSwitch(c, key, title, note, v, false)
}

// ---- 常规 ----

func (s *S) generalTab(c *ui.Context) {
	s.edit(func(st *Settings) bool {
		changed := false
		kit.SettingBox(c, "box-ui", "界面", func() {
			changed = choose(c, "open-in", "启动页面", "", &st.OpenIn, 0, []string{"", "chat"}, []string{"首页", "AI 助手"}) || changed
			grid := 0
			if st.LibraryGrid {
				grid = 1
			}
			kit.SettingRow(c, "card-view", "卡片布局", "适用于资料库，开局页和编成方案页固定为网格", func() ui.Element {
				return ui.Segmented(c, &grid, "列表", "网格").Shrink(0)
			})
			if (grid == 1) != st.LibraryGrid {
				st.LibraryGrid, changed = grid == 1, true
			}
		})
		return changed
	})
	kit.SettingBox(c, "box-perm", "操作权限", func() { s.permRow(c) })
}

// permRow 是操作权限的下拉（和侧栏底部、AI 助手输入框左下角的是同一项）。
func (s *S) permRow(c *ui.Context) {
	cur := s.d.Settings().Permission
	at := 1 // 没设过 = read
	names := make([]string, len(permLevels))
	for i, lv := range permLevels {
		names[i] = lv.name
		if lv.id == cur {
			at = i
		}
	}
	if s.d.ChoosePermission == nil {
		kit.SettingRow(c, "perm", permLevels[at].name, permLevels[at].desc, nil)
		return
	}
	i := at
	kit.SettingRow(c, "perm", "操作权限", permLevels[at].desc, func() ui.Element { return kit.Choice(c, &i, names) })
	if i != at {
		s.d.ChoosePermission(permLevels[i].id)
	}
}

// ---- 培育 ----

// userWaits 是「最长等待时间」几档（值存 settings.json 的 user_wait，秒）。
var userWaits = [][2]string{{"30", "30 秒"}, {"60", "1 分钟"}, {"120", "2 分钟"}, {"180", "3 分钟"}, {"300", "5 分钟"}}

// liveChoices 是「培育结束 LIVE」几种（值存 settings.json 的 live，hiro.cli.play_prefs 变成 HIRO_LIVE / HIRO_PHOTO_PICK）。
var liveChoices = [][2]string{
	{"play", "播放，自动选择照片"},
	{"play_pick", "播放，手动选择照片"},
	{"watch", "暂停，手动观看"},
	{"pick", "跳过，手动选择照片"},
	{"auto", "跳过，自动选择照片"},
}

func split(pairs [][2]string) (vals, labels []string) {
	for _, p := range pairs {
		vals, labels = append(vals, p[0]), append(labels, p[1])
	}
	return vals, labels
}

const (
	hifGuidesLabel          = "H.I.F 按偶像攻略选卡"
	gkmsLabel               = "使用 GKMS 规划路线和选卡"
	formationReservedLabel  = "固定写入 18–20 号编成位"
	scanBeforeStartLabel    = "开局前补充扫描回忆"
	memorySlicesLabel       = "增量扫描回忆"
	memoryScanResumeLabel   = "扫描中断后继续"
	cardFilterIdolLabel     = "按头像筛选偶像"
	cardFilterSupportLabel  = "按类型筛选支援卡"
	retryHandoffLabel       = "再挑战前等待手动接管"
	produceAILabel          = "培育决策辅助"
	assistantLabel          = "AI 助手"
	aiShotsLabel            = "错误分析附带游戏画面"
	examUINetLabel          = "使用神经网络出牌模型"
	examUINetResidentLabel  = "模型常驻内存"
	examProbeLabel          = "首回合读取审查日程"
	examEngineLabel         = "使用独立考试引擎（种子反推）"
	examEngineNote          = "通过开局手牌反推随机种子，预知后续抽牌后搜索出牌。H.I.F 得分较大薯ki ++提升超 50%++ *。开启后接管 H.I.F、初、N.I.A 的全部考试，练习课和偶像之路不受影响。未能确定种子时，改用该引擎的普通搜索"
	examEngineNoSeedText    = "当前仅使用该引擎的普通搜索，未启用种子反推（沿用旧设置）。关闭后重新开启即可启用种子反推。"
	examEngineWarnTitle     = "红玩算法"
	examEngineWarnBody      = "会利用画面上不可见的信息。使用过的对局将单独标记，不计入正常战绩。"
	examEngineUntestedNote  = "* 依据公开评测的平均分。本机版本尚未完整测试，初、N.I.A 暂无数据。"
	examProbeEngineOnNote   = "独立考试引擎反推种子时需要，已自动开启"
	examProbeEngineNeedNote = "独立考试引擎反推种子时需要。关闭时，引擎改用普通搜索"
)

// produceTab 是「培育」：改了只影响之后开的局。
func (s *S) produceTab(c *ui.Context) {
	s.edit(func(st *Settings) bool {
		changed := false
		vals, labels := split(userWaits)
		kit.SettingBox(c, "box-wait", "等待操作", func() {
			changed = choose(c, "user-wait", "最长等待时间", "超时后，剧情和 LIVE 将关闭游戏，照片使用默认选择。等待过久可能导致游戏断线",
				&st.UserWait, 1, vals, labels) || changed
			changed = choose(c, "unread-story", "未读剧情", "", &st.UnreadStory, 0, []string{"skip", "stop"}, []string{"自动跳过", "暂停等待"}) || changed
			lv, ln := split(liveChoices)
			changed = dropdown(c, "live", "培育结束 LIVE", "", &st.Live, 0, lv, ln) || changed
		})
		kit.SettingBox(c, "box-retry", "考试未通过", func() {
			changed = choose(c, "retry-max", "再挑战次数上限", "仅使用免费次数和再挑战券，不消耗ジュエル",
				&st.RetryMax, 3, []string{"0", "1", "2", "3"}, []string{"0 次", "1 次", "2 次", "3 次"}) || changed
			changed = kit.SettingSwitch(c, "retry-handoff", retryHandoffLabel, "最长等待 "+labels[choiceIndex(st.UserWait, vals, 1)], &st.RetryHandoff, false) || changed
		})
		kit.SettingBox(c, "box-route", "选卡与路线", func() {
			changed = kit.SettingSwitch(c, "hif-guides", hifGuidesLabel, "", &st.HifGuides, false) || changed
			changed = offSwitch(c, "gkms-produce", gkmsLabel, "需本机已安装 GKMS，不支持的步骤使用内置策略", &st.GkmsOff, true) || changed
		})
		kit.SettingBox(c, "box-formation", "编成", func() {
			changed = offSwitch(c, "formation-reserved", formationReservedLabel, "将覆盖这三个位置的现有编成。关闭后仅使用空位，无空位时暂停并询问", &st.FormationAnySlot, true) || changed
			// 补充扫描靠增量扫描：关了增量就灰掉，存着的值不动
			changed = needSwitch(c, "scan-before-start", scanBeforeStartLabel, "距上次扫描超过 1 天时执行，最长 3 分钟", &st.ScanBeforeStart, !st.MemorySlicesOff) || changed
		})
		kit.Disclosure(c, "produce-more", "高级", "查找与扫描", &s.scanMore, func() {
			kit.SettingBox(c, "box-scan", "查找与扫描", func() {
				changed = kit.SettingSwitch(c, "card-search-filter-idol", cardFilterIdolLabel, "查找偶像卡前先筛选。尚未实机验证", &st.CardSearchFilterIdol, false) || changed
				changed = kit.SettingSwitch(c, "card-search-filter-support", cardFilterSupportLabel, "查找支援卡前先筛选，仅适用于自有卡。尚未实机验证", &st.CardSearchFilterSupport, false) || changed
				changed = offSwitch(c, "memory-slices", memorySlicesLabel, "仅扫描新增回忆。关闭后每次完整扫描，且开局前不再补充扫描", &st.MemorySlicesOff, true) || changed
				changed = offSwitch(c, "memory-scan-resume", memoryScanResumeLabel, "", &st.MemoryScanResumeOff, !st.MemorySlicesOff) || changed
			})
		})
		return changed
	})
}

// ---- AI 模型 ----

// aiUseBox：AI 用在哪（设计 2026-12-04），缺省都开，关了才记 *_off。
func (s *S) aiUseBox(c *ui.Context) {
	s.edit(func(st *Settings) bool {
		changed := false
		kit.SettingBox(c, "box-ai", "使用范围", func() {
			changed = offSwitch(c, "ai-produce", produceAILabel, "用于选择行动、选卡和识别未知画面。关闭后仅使用规则和算法", &st.ProduceAIOff, true) || changed
			changed = offSwitch(c, "ai-assistant", assistantLabel, "用于对话，并在任务出错时自动分析原因", &st.AssistantOff, true) || changed
			changed = offSwitch(c, "ai-shots", aiShotsLabel, "画面中可能包含昵称和 ID", &st.ErrorShotsToModelOff, true) || changed
		})
		return changed
	})
}

// ---- 运行环境 ----

func (s *S) envTab(c *ui.Context, h plugin.Host) {
	ui.Text(c, "版本").FontSize(kit.FLead).FontWeight(650).TextColor(kit.Ink)
	s.updateSection(c, h)
	ui.Text(c, "组件").FontSize(kit.FLead).FontWeight(650).TextColor(kit.Ink).Padding(kit.S3, 0, 0, 0)
	if s.boot == nil {
		s.boot = &BootStatus{}
		s.Recheck(h)
	}
	s.envSection(c, h)
	// 游戏数据正在更新时也不能重装：重装会换掉 .venv，还会撞上 hiro data update 的锁（#230 复审）
	reBusy := s.booting || s.data.updating
	if !s.boot.Ready || reBusy {
		s.reinstallAsk = false
	}
	// 重装要先确认（用户 11-30 定：原来一点就开始重跑安装脚本，和旁边的普通按钮长得一样）
	if s.boot.Ready && !s.reinstallAsk {
		ui.Column(c).Radius(kit.R12).Border(kit.Hair, kit.Line).Background(kit.CardBg).Children(func() {
			kit.SettingRow(c, "reinstall-row", "重装运行环境", "需要联网，期间无法开局。设置和对局记录不受影响", func() ui.Element {
				if kit.Secondary(c, "重新安装…").Key("reinstall").Label("重装运行环境").Disabled(reBusy).Clicked() && !reBusy {
					s.reinstallAsk = true
				}
				return ui.Element{}
			})
		})
	}
	if s.reinstallAsk {
		kit.Callout(c, "reinstall-confirm", kit.CalloutWarn, "确认重装运行环境？",
			"将重新运行安装程序，已完成的步骤会跳过。需要联网，期间无法开局。\n游戏数据会一并检查更新，设置和对局记录不受影响；中途失败时联网后重试。", false,
			kit.Act{Label: "确认重装", Do: func() {
				s.reinstallAsk = false
				if err := s.d.BootReset(); err == nil {
					s.boot.Ready = false
					s.installEnv(h)
				}
			}},
			kit.Act{Label: "取消", Do: func() { s.reinstallAsk = false }})
	}
}

// ---- 开局默认 ----

// startModes 是「默认模式」能选的几种（值存 start-prefs.json 的 mode）。
var startModes = [][2]string{{"hif", "H.I.F"}, {"hajime", "初"}, {"nia", "N.I.A"}, {"tower", "偶像之路"}, {"tops", "TOPS"}}

func difficulty(c *ui.Context, kind, title string, v *string) bool {
	vals := common.Difficulties[kind]
	names := make([]string, len(vals))
	for i, d := range vals {
		names[i] = strings.ToUpper(d)
	}
	return choose(c, kind+"-diff", title, "", v, 0, vals, names)
}

func (s *S) startTab(c *ui.Context, h plugin.Host) {
	kit.Note(c, "开局页的初始值，可在开局页按局调整。首页「再打一把」同样使用此处的双倍券、活动模式和继续本战设置。")
	p := common.LoadStartPrefs(h.Home())
	st := s.d.Settings()
	exam := common.ExamConfig{NeuralOff: st.ExamUINetOff, Engine: st.ExamEngineGakumas, Seedlock: st.ExamEngineSeedlock && st.ExamScheduleProbe}
	changed := false
	flag := func(key, title, note string, v **bool) {
		on := common.On(*v)
		if kit.SettingSwitch(c, key, title, note, &on, false) {
			*v, changed = &on, true
		}
	}
	kit.SettingBox(c, "box-common", "通用", func() {
		vals, labels := split(startModes)
		changed = dropdown(c, "start-mode", "默认模式", "", &p.Mode, 1, vals, labels) || changed
		flag("boost", "使用双倍券", "同时使用ノート数与支援強化Pt 双倍券", &p.Boost)
		flag("event", "活动模式", "适用于 H.I.F、初、N.I.A。游戏内无活动时请关闭，否则无法开局", &p.Event)
	})
	kit.SettingBox(c, "box-modes", "模式", func() {
		flag("then-main", "H.I.F：选拔通过后继续本战", "使用本次获得的选拔回忆", &p.ThenMain)
		changed = difficulty(c, "hajime", "初：难度", &p.HajimeDiff) || changed
		changed = difficulty(c, "nia", "N.I.A：难度", &p.NiaDiff) || changed
	})
	head := kit.SettingBox(c, "box-exam", "考试出牌", func() {
		for _, m := range []struct {
			id, name string
			groups   []string
		}{{"hif", "H.I.F", []string{"hif-q", "hif-m"}}, {"hajime", "初", []string{"hajime"}}, {"nia", "N.I.A", []string{"nia"}}} {
			ui.Column(c).Key("exam-" + m.id).Gap(kit.S3).Padding(kit.S4).Children(func() {
				hint := exam.Hint(m.id)
				if exam.Engine {
					hint = "由独立考试引擎接管"
					if m.id == "hajime" {
						hint += "，练习课除外"
					}
				}
				modeHead(c, m.name, hint)
				ui.Row(c).GapX(kit.S6).GapY(kit.S3).Wrap().Children(func() {
					fast, search := exam.Algos(m.id)
					for _, g := range m.groups {
						for _, r := range common.ExamRounds[g] {
							cur := p.Search(g, r)
							if on := examChoice(c, "def-"+g+"-"+r.Key, r.Name, cur, exam.Takes(r.Key), fast, search); on != cur {
								p, changed = p.WithSearch(g, r.Key, on), true
							}
						}
					}
				})
			})
		}
		ui.Column(c).Key("exam-tower").Padding(kit.S4).Children(func() { modeHead(c, "偶像之路", "固定使用 **GNRPA**") })
	})
	if s.scrollTo == "exam" {
		head.ScrollIntoView()
		s.scrollTo = ""
	}
	if changed {
		s.prefsErr = ""
		if err := common.SaveStartPrefs(h.Home(), p); err != nil {
			s.prefsErr = err.Error()
		}
	}
	if s.prefsErr != "" {
		ui.Text(c, "默认设置保存失败："+s.prefsErr).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
	}
	algoTable(c, exam)
	more := kit.Disclosure(c, "exam-more", "考试出牌高级设置", "", &s.examMore, func() { s.examAdvanced(c) })
	if s.scrollTo == "engine" {
		more.ScrollIntoView()
		s.scrollTo = ""
	}
}

func modeHead(c *ui.Context, name, hint string) {
	ui.Row(c).GapX(kit.S4).GapY(kit.S0).AlignItems(ui.Center).Wrap().Children(func() {
		ui.Text(c, name).FontSize(kit.FBody).FontWeight(600).TextColor(kit.Ink)
		kit.RichNote(c, hint)
	})
}

// examChoice 画一场考试「名字 + 两种算法」，返回现在选没选第二种（搜索）。taken：归独立考试引擎管，灰掉。
func examChoice(c *ui.Context, key, name string, search, taken bool, fast, slow string) bool {
	i := 0
	if search {
		i = 1
	}
	ui.Row(c).Key(key).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
		ink := kit.Ink2
		if taken {
			ink = kit.Ink3
		}
		ui.Text(c, name).FontSize(kit.FSmall).TextColor(kit.InkOf(ink)).SingleLine()
		ui.Segmented(c, &i, fast, slow).Label(name).Disabled(taken).Shrink(0)
	})
	return i == 1
}

// algoRows：用时 = 本机对局记录统计；得分 = 离线测试相对 UINet 2.2 的平均差（hiro-card-lab）。没测过的写「暂无数据」，不估。
// 高于基准绿字、低于红字，没有明显差异的不着色。
var algoRows = [][]string{
	{"大薯ki", "多数 1 秒内，最长约 10 秒", "+++22%++", "~~不适用~~", "~~不适用~~", "H.I.F（推荐）"},
	{"薯ki", "约 0.015 秒", "+++10%++", "−2%（无明显差异）", "--−5%--", "H.I.F"},
	{"UINet 2.2", "约 0.015 秒", "基准", "基准", "基准", "初、N.I.A"},
	{"UINet 2.1", "约 0.03 秒", "--−4%--", "--−7%--", "--−10%--", "备用"},
	{"GNRPA", "约 5 秒；H.I.F 本战 15 秒", "--−11%-- *", "~~暂无数据~~", "~~暂无数据~~", "初、N.I.A、偶像之路"},
}

// algoPurpose 是一种算法现在用在哪：H.I.F 的搜索档跟着设置变，别的照表。
func algoPurpose(row []string, exam common.ExamConfig) string {
	_, search := exam.Algos("hif")
	switch {
	case row[0] == common.AlgoBigSoki && search != row[0]:
		return "H.I.F（未启用）"
	case row[0] == "GNRPA" && search == row[0]:
		return "H.I.F、" + row[len(row)-1]
	}
	return row[len(row)-1]
}

func algoTable(c *ui.Context, exam common.ExamConfig) {
	widths := []float32{1, 1.9, 1, 1.4, 1, 1.5}
	kit.SettingBox(c, "box-algo", "算法对比", func() {
		kit.TableRow(c, "algo-head", widths, []string{"算法", "每步用时", "H.I.F 得分", "N.I.A 得分", "初 得分", "用途"}, true)
		for i, r := range algoRows {
			r = append(append([]string(nil), r[:len(r)-1]...), algoPurpose(r, exam))
			kit.TableRow(c, "algo-"+strconv.Itoa(i), widths, r, false)
		}
	})
	kit.Note(c, strings.Join([]string{
		"得分为离线测试中相对 UINet 2.2 的平均差异。用时为本机实测，取决于 CPU 性能。",
		"* 以每步 1 秒测得，低于实际使用的时限。",
	}, "\n"))
}

// examAdvanced 是「考试出牌高级设置」：神经网络模型、常驻、审查日程、独立考试引擎。
func (s *S) examAdvanced(c *ui.Context) {
	s.edit(func(st *Settings) bool {
		changed := false
		kit.SettingFrame(c).Children(func() {
			changed = offSwitch(c, "exam-uinet", examUINetLabel, "**强烈建议开启。**包括薯ki、大薯ki 和 UINet，在 CPU 上运行，用时取决于 CPU 性能。关闭后，H.I.F、初、N.I.A 均仅可使用社区规则或 GNRPA",
				&st.ExamUINetOff, true) || changed
			// 关了模型时灰掉，存着的值不动
			changed = needSwitch(c, "exam-uinet-resident", examUINetResidentLabel, "加快开局。约占用 240 MB，H.I.F 与 N.I.A / 初的模型各另占约 150 MB",
				&st.ExamUINetResident, !st.ExamUINetOff) || changed
			probe, lock := "适用于 H.I.F、初、N.I.A 的考试，用于获取回合属性和三项倍率", false
			if st.ExamEngineGakumas && st.ExamEngineSeedlock {
				probe = examProbeEngineNeedNote
				if st.ExamScheduleProbe {
					probe, lock = examProbeEngineOnNote, true
				}
			}
			changed = kit.SettingSwitch(c, "exam-probe", examProbeLabel, probe, &st.ExamScheduleProbe, lock) || changed
			// 一个开关管引擎和种子反推两项（12-27 用户：两者当成一个功能）；反推要审查日程，一起打开。
			// 以前只开了引擎、没开种子还原的，不替用户改，写明现在是普通搜索
			engine := st.ExamEngineGakumas
			ui.Column(c).Key("exam-engine-box").Children(func() {
				if kit.SettingSwitch(c, "exam-engine", examEngineLabel, examEngineNote, &engine, false, "实验功能") {
					st.ExamEngineGakumas, st.ExamEngineSeedlock, changed = engine, engine, true
					st.ExamScheduleProbe = st.ExamScheduleProbe || engine
				}
				ui.Column(c).Gap(kit.S3).Padding(0, kit.S4, kit.S4, kit.S4).Children(func() {
					if st.ExamEngineGakumas && !st.ExamEngineSeedlock {
						kit.Callout(c, "exam-engine-noseed", kit.CalloutInfo, "", examEngineNoSeedText, false)
					}
					kit.Callout(c, "exam-engine-warn", kit.CalloutRed, examEngineWarnTitle, examEngineWarnBody, false)
					kit.Note(c, examEngineUntestedNote)
				})
			})
		})
		return changed
	})
}
