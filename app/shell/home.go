package shell

import (
	"fmt"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/labels"
)

// 首页（11-30 界面美化，规程 digital-hiro/.temp/console-polish-20261130/GOAL.md）：打开 3 秒内看出三件事——
// 游戏连上没有；有没有任务在跑、跑到哪了；下一步该点哪。四种状态各自设计过：第一次用（没连游戏 / 没填 Key）、
// 空闲、有任务在跑、上一局出错或有待确认。HomeModel 是画首页要的全部数据，三种方案（A / B / C）读同一份。

// 首页状态。
const (
	HomeSetup   = "setup"   // 第一次用：还没连游戏，或者还没填 Key
	HomeIdle    = "idle"    // 空闲
	HomeRunning = "running" // 有任务在跑
	HomeFailed  = "failed"  // 上一局出错
	HomePending = "pending" // 有待确认的事
)

// HomeCheck 是首页的一项准备状态（游戏连接、AI 模型）。
type HomeCheck struct {
	Name   string // 游戏 / AI 模型
	Value  string // 学マス（PlayCover）已连接 / 没找到游戏窗口
	OK     bool
	Fix    string // 没好时能点的下一步（检测连接 / 去填 Key）
	DoFix  func()
	Option bool // 可以先不弄（AI 模型：不填也能按规则打）
}

// HomeIdol 是首页的主角偶像：在跑的那局，或者上一局。
type HomeIdol struct {
	Art, Attr, Name string
	Frame           string // 在跑时的游戏画面（9:16）
}

// HomeLive 是在跑的任务。
type HomeLive struct {
	Title    string  // 初 · 月村手毬
	Phase    string  // 第 5 步 · 商店
	Detail   string  // P 点数 241：买「青汁」……
	Source   string  // 谁定的（rule / gnrpa / deepseek…）
	Elapsed  string  // 12 分钟
	Progress float64 // 0..1；<0 不知道
	Open     func()
	frame    string // 最新的游戏画面（首页主角图）
}

// HomeAlert 是要你处理的事：上一局出错，或者有待确认。
type HomeAlert struct {
	Title, Reason, When string
	Next                []HomeAct // 第一个是主按钮
}

// HomeAct 是一个能点的下一步。
type HomeAct struct {
	Label string
	Do    func()
}

// HomeEntry 是一个入口（开始培育 / 领日常奖励）。
type HomeEntry struct {
	Label, Sub string
	Art, Attr  string
	Icon       *ui.SVG
	Hint       string // 现在还开始不了的原因（写在说明的位置、卡片变淡）；照样能点开弹窗看，弹窗里也写着原因
	Do         func()
}

// HomeRecent 是最近一局的一行。
type HomeRecent struct {
	Label, Kind, State, When string
}

// HomeModel 是首页要画的全部东西。
type HomeModel struct {
	State  string
	Title  string   // 制作人，今天也来培育吧
	Chips  []string // PLv 65 / AP 87/100 / 本月 约 ¥3.24
	Checks []HomeCheck
	Idol   HomeIdol
	Live   *HomeLive
	Alert  *HomeAlert
	Start  HomeEntry
	Daily  HomeEntry
	More   []HomeAct // 别的入口：开局页、资料库……
	Recent []HomeRecent
}

// pending 是还没好的准备项（不含可以先不弄的）。
func (m *HomeModel) pending() []HomeCheck {
	var out []HomeCheck
	for _, ch := range m.Checks {
		if !ch.OK && !ch.Option {
			out = append(out, ch)
		}
	}
	return out
}

// headline 是首页那句状态大字。
func (m *HomeModel) headline() (string, string) {
	switch m.State {
	case HomeSetup:
		if p := m.pending(); len(p) > 0 {
			return "先连上游戏", "连上之后就能开始培育、领日常奖励"
		}
		return "还差一步", "填好 AI 模型的 Key，认不出的画面也能自己处理"
	case HomeRunning:
		if m.Live != nil {
			return "正在打：" + m.Live.Title, m.Live.Phase
		}
		return "有任务在跑", ""
	case HomeFailed:
		if m.Alert != nil {
			return m.Alert.Title, m.Alert.Reason
		}
	case HomePending:
		if m.Alert != nil {
			return m.Alert.Title, m.Alert.Reason
		}
	}
	return "一切就绪", "游戏已连接，可以开始了"
}

func call(f func()) {
	if f != nil {
		f()
	}
}

// ---- 共用件 ----

// homeCheckRow 是一行准备状态：色点 + 名字 + 值 +（没好时）下一步。
func homeCheckRow(c *ui.Context, key string, ch HomeCheck) {
	dot, val := kit.Good, kit.Ink2
	switch {
	case !ch.OK && ch.Option:
		dot = kit.Ink3
	case !ch.OK:
		dot, val = kit.Bad, kit.Ink
	}
	ui.Row(c).Key(key).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
		ui.Box(c).Size(8, 8).Radius(4).Background(dot).Shrink(0)
		ui.Text(c, ch.Name).FontSize(kit.FSmall).TextColor(kit.Ink2).Shrink(0)
		ui.Text(c, ch.Value).FontSize(kit.FSmall).TextColor(val).SingleLine().Ellipsis("…").Shrink(1)
		if !ch.OK && ch.Fix != "" {
			if kit.Ghost(c, ch.Fix+" ›").Key(key + "-fix").Clicked() {
				call(ch.DoFix)
			}
		}
	})
}

// homeChips 是账号数值的小标签。
func homeChips(c *ui.Context, chips []string) {
	if len(chips) == 0 {
		return
	}
	ui.Row(c).Gap(kit.S3).Wrap().Children(func() {
		for _, s := range chips {
			ui.Text(c, s).FontSize(kit.FNote).TextColor(kit.Ink2).Padding(kit.S1, kit.S4).Radius(99).Background(kit.Surface2).Border(kit.Hair, kit.Line).SingleLine()
		}
	})
}

// homeEntryCard 是一个入口大卡；有 Hint 时字变淡、说明换成原因（照样能点）。
func homeEntryCard(c *ui.Context, key string, e HomeEntry, compact bool) {
	b := ui.ButtonBase(c).Key(key).Label(e.Label).Justify(ui.Start).AlignItems(ui.Center).Gap(kit.S4).
		Padding(kit.S5).Radius(kit.R16).Background(kit.CardBg).Border(kit.Hair, kit.LineStr)
	if b.Hovered() {
		b = b.Border(1, kit.Brand)
	}
	size := float32(56)
	if compact {
		size = 44
	}
	if b.Children(func() {
		switch {
		case e.Art != "":
			kit.Thumb(c, e.Art, size, size, kit.R12)
		case e.Icon != nil:
			ui.Column(c).Size(size, size).Radius(kit.R12).Background(kit.BrandT).Center().Shrink(0).Children(func() {
				ui.Icon(c, e.Icon).FontSize(size * 0.42).TextColor(kit.WarnInk)
			})
		}
		ui.Column(c).Gap(kit.S1).Grow(1).Shrink(1).Children(func() {
			ui.Text(c, e.Label).FontSize(kit.FLead).FontWeight(700).TextColor(homeEntryInk(e)).SingleLine()
			sub := e.Sub
			if e.Hint != "" {
				sub = e.Hint
			}
			ui.Text(c, sub).FontSize(kit.FNote).TextColor(kit.Ink2).MaxLines(2).Ellipsis("…")
		})
		ui.Text(c, "›").FontSize(kit.FHead).TextColor(kit.Ink3).Shrink(0)
	}).Clicked() {
		call(e.Do)
	}
}

// homeLiveBody 是在跑任务的进度：标题、阶段、细节、进度条。
func homeLiveBody(c *ui.Context, l *HomeLive) {
	ui.Column(c).Gap(kit.S2).Grow(1).Shrink(1).Children(func() {
		ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
			kit.StatePill(c, "running")
			if l.Elapsed != "" {
				ui.Text(c, "已用时 "+l.Elapsed).FontSize(kit.FNote).TextColor(kit.Ink2).SingleLine()
			}
		})
		ui.Text(c, l.Title).FontSize(kit.FHead).FontWeight(700).TextColor(kit.Ink).MaxLines(1).Ellipsis("…")
		ui.Row(c).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
			ui.Text(c, l.Phase).FontSize(kit.FSmall).FontWeight(600).TextColor(kit.Ink).SingleLine()
			if l.Source != "" {
				kit.SourceTag(c, l.Source)
			}
		})
		if l.Detail != "" {
			ui.Text(c, l.Detail).FontSize(kit.FSmall).TextColor(kit.Ink2).MaxLines(2).Ellipsis("…")
		}
		if l.Progress >= 0 {
			ui.Progress(c, l.Progress).Height(6)
		}
	})
}

// homeAlertCard 是出错 / 待确认的卡：原因 + 下一步按钮（第一个是主按钮）。
func homeAlertCard(c *ui.Context, key string, a *HomeAlert, failed bool) {
	bg, line, ic, icc := kit.WarnT, kit.LineStr, kit.IcAlert, kit.WarnInk
	if failed {
		bg, line, icc = kit.BadT, ui.RGBA(210, 59, 59, 0.35), kit.Bad
	}
	ui.Row(c).Key(key).Gap(kit.S4).Padding(kit.S5).Radius(kit.R16).Background(bg).Border(kit.Hair, line).Children(func() {
		ui.Icon(c, ic).FontSize(20).TextColor(icc).Shrink(0)
		ui.Column(c).Gap(kit.S2).Grow(1).Shrink(1).Children(func() {
			ui.Text(c, a.Title).FontSize(kit.FLead).FontWeight(700).TextColor(kit.Ink).Wrap()
			if a.Reason != "" {
				ui.Text(c, a.Reason).FontSize(kit.FSmall).TextColor(kit.Ink).Wrap()
			}
			if a.When != "" {
				ui.Text(c, a.When).FontSize(kit.FNote).TextColor(kit.Ink2)
			}
			homeActs(c, key, a.Next)
		})
	})
}

// homeActs 是一排下一步：第一个主按钮，后面描边按钮。
func homeActs(c *ui.Context, key string, acts []HomeAct) {
	if len(acts) == 0 {
		return
	}
	ui.Row(c).Gap(kit.S3).Wrap().Padding(kit.S1, 0, 0, 0).Children(func() {
		for i, x := range acts {
			var b ui.Element
			if i == 0 {
				b = kit.Primary(c, x.Label)
			} else {
				b = kit.Secondary(c, x.Label)
			}
			if b.Key(fmt.Sprintf("%s-act-%d", key, i)).Clicked() {
				call(x.Do)
			}
		}
	})
}

// homeRecentList 是最近几局（一行一局：状态点 + 名字 + 时间）。
func homeRecentList(c *ui.Context, rs []HomeRecent) {
	if len(rs) == 0 {
		return
	}
	ui.Column(c).Gap(kit.S1).Children(func() {
		kit.Section(c, "最近")
		for i, r := range rs {
			ui.Row(c).Key(fmt.Sprintf("home-recent-%d", i)).Gap(kit.S3).AlignItems(ui.Center).Padding(kit.S2, 0).Children(func() {
				kit.StatePillOf(c, r.Kind, r.State)
				ui.Text(c, r.Label).FontSize(kit.FSmall).TextColor(kit.Ink).SingleLine().Ellipsis("…").Grow(1).Shrink(1)
				ui.Text(c, r.When).FontSize(kit.FNote).TextColor(kit.Ink2).Shrink(0)
			})
		}
	})
}

// homeSetupList 是第一次用的准备清单：每项一行，没好的给下一步；第一项没好的用主按钮。
func homeSetupList(c *ui.Context, m *HomeModel) {
	primary := true
	ui.Column(c).Gap(0).Radius(kit.R16).Background(kit.CardBg).Border(kit.Hair, kit.LineStr).Children(func() {
		for i, ch := range m.Checks {
			ui.Row(c).Key(fmt.Sprintf("home-setup-%d", i)).Gap(kit.S4).AlignItems(ui.Center).Padding(kit.S4, kit.S5).
				BorderColor(kit.Line).BorderWidth(map[bool]float32{true: 0, false: kit.Hair}[i == 0], 0, 0, 0).Children(func() {
				bg, fg, mark := kit.Surface2, kit.Ink2, fmt.Sprint(i+1)
				if ch.OK {
					bg, fg, mark = kit.GoodT, kit.Good, "✓"
				}
				ui.Column(c).Size(28, 28).Radius(14).Background(bg).Center().Shrink(0).Children(func() {
					ui.Text(c, mark).FontSize(kit.FSmall).FontWeight(700).TextColor(fg)
				})
				ui.Column(c).Gap(kit.S0).Grow(1).Shrink(1).Children(func() {
					name := ch.Name
					if ch.Option {
						name += "（可以先跳过）"
					}
					ui.Text(c, name).FontSize(kit.FBody).FontWeight(650).TextColor(kit.Ink)
					ui.Text(c, ch.Value).FontSize(kit.FNote).TextColor(kit.Ink2).MaxLines(2).Ellipsis("…")
				})
				if !ch.OK && ch.Fix != "" {
					var b ui.Element
					if primary {
						b, primary = kit.Primary(c, ch.Fix), false
					} else {
						b = kit.Secondary(c, ch.Fix)
					}
					if b.Key(fmt.Sprintf("home-setup-%d-fix", i)).Clicked() {
						call(ch.DoFix)
					}
				}
			})
		}
	})
}

// ---- 方案 A：状态行 + 一张随状态变的主卡 + 两个入口 ----

func homeVariantA(c *ui.Context, m *HomeModel) {
	ui.Column(c).Gap(kit.S5).Children(func() {
		ui.Column(c).Gap(kit.S3).Children(func() {
			ui.Text(c, m.Title).FontSize(kit.FTitle).FontWeight(700).TextColor(kit.Ink)
			homeChips(c, m.Chips)
		})
		// 准备状态一行排开（第一次用时下面的清单已经逐项写了，不重复）
		if m.State != HomeSetup {
			ui.Row(c).Gap(kit.S6).Wrap().Padding(kit.S3, kit.S5).Radius(kit.R12).Background(kit.CardBg).Border(kit.Hair, kit.Line).Children(func() {
				for i, ch := range m.Checks {
					homeCheckRow(c, fmt.Sprintf("home-check-%d", i), ch)
				}
			})
		}
		switch m.State {
		case HomeSetup:
			kit.Section(c, "开始前还差这几步")
			homeSetupList(c, m)
		case HomeRunning:
			if m.Live != nil {
				ui.Row(c).Gap(kit.S5).Padding(kit.S5).Radius(kit.R16).Background(kit.CardBg).Border(1, kit.Brand).AlignItems(ui.Center).Children(func() {
					homeIdolArt(c, m.Idol, 72, 128)
					homeLiveBody(c, m.Live)
					if kit.Primary(c, "查看运行状态").Key("home-live-open").Clicked() {
						call(m.Live.Open)
					}
				})
			}
		case HomeFailed, HomePending:
			if m.Alert != nil {
				homeAlertCard(c, "home-alert", m.Alert, m.State == HomeFailed)
			}
		}
		ui.Grid(c).Columns(2).Gap(kit.S4).Children(func() {
			homeEntryCard(c, "home-start", m.Start, m.State != HomeIdle)
			homeEntryCard(c, "home-daily", m.Daily, m.State != HomeIdle)
		})
		homeRecentList(c, m.Recent)
	})
}

// homeIdolArt 是主角偶像图：在跑时放游戏画面（9:16），否则放卡面；都没有时浅色占位。
func homeIdolArt(c *ui.Context, idol HomeIdol, w, h float32) {
	switch {
	case idol.Frame != "":
		kit.Thumb(c, idol.Frame, w, h, kit.R12)
	case idol.Art != "":
		kit.Thumb(c, idol.Art, w, w, kit.R12)
	default:
		ui.Column(c).Size(w, w).Radius(kit.R12).Background(kit.Surface2).Center().Shrink(0).Children(func() {
			kit.Logo(c, w*0.4)
		})
	}
}

// ---- 方案 B「初星舞台」：左边大卡面做主角，右边状态大字 + 一个主按钮 ----

func homeVariantB(c *ui.Context, m *HomeModel) {
	head, sub := m.headline()
	ui.Column(c).Gap(kit.S6).Children(func() {
		ui.Row(c).Gap(kit.S7).AlignItems(ui.Stretch).Padding(kit.S7).Radius(kit.R20).Background(kit.CardBg).Border(kit.Hair, kit.LineStr).
			Shadow(0, 6, 24, 0, ui.RGBA(120, 60, 10, 0.06)).Children(func() {
			homeStage(c, m)
			ui.Column(c).Gap(kit.S4).Grow(1).Shrink(1).Children(func() {
				ui.Text(c, m.Title).FontSize(kit.FSmall).TextColor(kit.Ink2)
				ui.Text(c, head).FontSize(kit.FDisplay).FontWeight(750).TextColor(kit.Ink).MaxLines(2).Ellipsis("…")
				if sub != "" {
					ui.Text(c, sub).FontSize(kit.FBody).TextColor(kit.Ink2).MaxLines(3).Ellipsis("…")
				}
				switch m.State {
				case HomeRunning:
					if m.Live != nil {
						if m.Live.Detail != "" {
							ui.Row(c).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
								if m.Live.Source != "" {
									kit.SourceTag(c, m.Live.Source)
								}
								ui.Text(c, m.Live.Detail).FontSize(kit.FSmall).TextColor(kit.Ink).MaxLines(2).Ellipsis("…").Shrink(1)
							})
						}
						if m.Live.Progress >= 0 {
							ui.Progress(c, m.Live.Progress).Height(6)
						}
						ui.Text(c, "已用时 "+m.Live.Elapsed).FontSize(kit.FNote).TextColor(kit.Ink2)
						homeActs(c, "home-live", []HomeAct{{Label: "查看运行状态", Do: m.Live.Open}})
					}
				case HomeFailed, HomePending:
					if m.Alert != nil {
						if m.Alert.When != "" {
							ui.Text(c, m.Alert.When).FontSize(kit.FNote).TextColor(kit.Ink2)
						}
						homeActs(c, "home-alert", m.Alert.Next)
					}
				case HomeSetup:
					// 第一次用：逐项写清楚（说明可换行），第一项没好的给主按钮
					ui.Column(c).Gap(kit.S4).Children(func() {
						for i, ch := range m.Checks {
							ui.Row(c).Key(fmt.Sprintf("home-setup-%d", i)).Gap(kit.S3).AlignItems(ui.Start).Children(func() {
								dot := kit.Good
								switch {
								case !ch.OK && ch.Option:
									dot = kit.Ink3
								case !ch.OK:
									dot = kit.Bad
								}
								ui.Box(c).Size(8, 8).Radius(4).Background(dot).Shrink(0).Margin(kit.S2, 0, 0, 0)
								ui.Column(c).Gap(kit.S0).Grow(1).Shrink(1).Children(func() {
									name := ch.Name
									if ch.Option && !ch.OK {
										name += "（可以先跳过）"
									}
									ui.Text(c, name).FontSize(kit.FSmall).FontWeight(650).TextColor(kit.Ink)
									ui.Text(c, ch.Value).FontSize(kit.FNote).TextColor(kit.Ink2).MaxLines(2).Ellipsis("…")
								})
							})
						}
						var acts []HomeAct
						for _, ch := range m.Checks {
							if !ch.OK && ch.Fix != "" {
								acts = append(acts, HomeAct{Label: ch.Fix, Do: ch.DoFix})
							}
						}
						homeActs(c, "home-setup", acts)
					})
				default:
					homeActs(c, "home-idle", []HomeAct{{Label: "开始培育", Do: m.Start.Do}, {Label: "领日常奖励", Do: m.Daily.Do}})
				}
				ui.Spacer(c)
				if m.State != HomeSetup {
					ui.Row(c).Gap(kit.S5).Wrap().Children(func() {
						for i, ch := range m.Checks {
							homeCheckRow(c, fmt.Sprintf("home-check-%d", i), ch)
						}
					})
				}
			})
		})
		homeChips(c, m.Chips)
		if m.State != HomeIdle {
			ui.Grid(c).Columns(2).Gap(kit.S4).Children(func() {
				homeEntryCard(c, "home-start", m.Start, true)
				homeEntryCard(c, "home-daily", m.Daily, true)
			})
		}
		homeRecentList(c, m.Recent)
	})
}

// homeStage 是方案 B 左边的「舞台」：在跑时是游戏画面，否则是偶像卡面 + 名字。
func homeStage(c *ui.Context, m *HomeModel) {
	ui.Column(c).Width(184).Shrink(0).Gap(kit.S3).Children(func() {
		switch {
		case m.State == HomeRunning && m.Idol.Frame != "":
			kit.Thumb(c, m.Idol.Frame, 184, 327, kit.R16)
		case m.Idol.Art != "":
			kit.Thumb(c, m.Idol.Art, 184, 184, kit.R16)
		default:
			ui.Column(c).Size(184, 184).Radius(kit.R16).Background(kit.Surface2).Center().Gap(kit.S3).Children(func() {
				kit.Logo(c, 64)
				ui.Text(c, "还没培育过").FontSize(kit.FNote).TextColor(kit.Ink2)
			})
		}
		if m.Idol.Name != "" {
			ui.Row(c).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
				if m.Idol.Attr != "" {
					ui.Box(c).Size(7, 7).Radius(4).Background(kit.AttrColor(m.Idol.Attr)).Shrink(0)
					ui.Text(c, labels.Attr(m.Idol.Attr)).FontSize(kit.FTag).TextColor(kit.Ink2).Shrink(0)
				}
				ui.Text(c, m.Idol.Name).FontSize(kit.FSmall).FontWeight(600).TextColor(kit.Ink).SingleLine().Ellipsis("…").Shrink(1)
			})
		}
	})
}

// ---- 方案 C「清单」：像 MAA / Raycast 的紧凑列表，状态一行、现在一块、能做的一列 ----

func homeVariantC(c *ui.Context, m *HomeModel) {
	ui.Column(c).Gap(kit.S5).MaxWidth(760).Children(func() {
		ui.Row(c).Gap(kit.S4).AlignItems(ui.End).Children(func() {
			ui.Text(c, m.Title).FontSize(kit.FTitle).FontWeight(700).TextColor(kit.Ink).Grow(1).Shrink(1)
			homeChips(c, m.Chips)
		})
		homeListGroup(c, "home-now", "现在", func() {
			for i, ch := range m.Checks {
				homeListRow(c, fmt.Sprintf("home-check-%d", i), func() {
					homeCheckRow(c, fmt.Sprintf("home-checkrow-%d", i), ch)
				})
			}
			switch m.State {
			case HomeRunning:
				if m.Live != nil {
					homeListRow(c, "home-live", func() {
						homeIdolArt(c, m.Idol, 40, 71)
						homeLiveBody(c, m.Live)
						if kit.Primary(c, "查看").Key("home-live-open").Clicked() {
							call(m.Live.Open)
						}
					})
				}
			case HomeFailed, HomePending:
				if m.Alert != nil {
					homeListRow(c, "home-alert", func() {
						col := kit.WarnInk
						if m.State == HomeFailed {
							col = kit.Bad
						}
						ui.Icon(c, kit.IcAlert).FontSize(18).TextColor(col).Shrink(0)
						ui.Column(c).Gap(kit.S1).Grow(1).Shrink(1).Children(func() {
							ui.Text(c, m.Alert.Title).FontSize(kit.FBody).FontWeight(650).TextColor(kit.Ink)
							ui.Text(c, m.Alert.Reason).FontSize(kit.FNote).TextColor(kit.Ink2).MaxLines(2).Ellipsis("…")
						})
						homeActs(c, "home-alert", m.Alert.Next[:min(len(m.Alert.Next), 1)])
					})
				}
			}
		})
		homeListGroup(c, "home-do", "可以做", func() {
			for i, e := range []HomeEntry{m.Start, m.Daily} {
				homeEntryRow(c, fmt.Sprintf("home-entry-%d", i), e)
			}
			for i, x := range m.More {
				homeListRow(c, fmt.Sprintf("home-more-%d", i), func() {
					b := kit.RowButton(c, fmt.Sprintf("home-more-btn-%d", i), x.Label, false).Grow(1)
					if b.Children(func() {
						ui.Text(c, x.Label).FontSize(kit.FSmall).TextColor(kit.Ink).Grow(1)
						ui.Text(c, "›").FontSize(kit.FLead).TextColor(kit.Ink3)
					}).Clicked() {
						call(x.Do)
					}
				})
			}
		})
		homeRecentList(c, m.Recent)
	})
}

// homeEntryRow 是方案 C 里的一个入口：整行可点（列表里不再套卡片）。
func homeEntryRow(c *ui.Context, key string, e HomeEntry) {
	b := ui.ButtonBase(c).Key(key).Label(e.Label).Justify(ui.Start).AlignItems(ui.Center).Gap(kit.S4).Padding(kit.S3, kit.S4).
		BorderColor(kit.Line).BorderWidth(0, 0, kit.Hair, 0)
	if b.Hovered() {
		b = b.Background(kit.Surface2)
	}
	if b.Children(func() {
		switch {
		case e.Art != "":
			kit.Thumb(c, e.Art, 40, 40, kit.R8)
		case e.Icon != nil:
			ui.Column(c).Size(40, 40).Radius(kit.R8).Background(kit.BrandT).Center().Shrink(0).Children(func() {
				ui.Icon(c, e.Icon).FontSize(18).TextColor(kit.WarnInk)
			})
		}
		ui.Column(c).Gap(kit.S0).Grow(1).Shrink(1).Children(func() {
			ui.Text(c, e.Label).FontSize(kit.FBody).FontWeight(650).TextColor(homeEntryInk(e)).SingleLine()
			sub := e.Sub
			if e.Hint != "" {
				sub = e.Hint
			}
			ui.Text(c, sub).FontSize(kit.FNote).TextColor(kit.Ink2).SingleLine().Ellipsis("…")
		})
		ui.Text(c, "›").FontSize(kit.FLead).TextColor(kit.Ink3).Shrink(0)
	}).Clicked() {
		call(e.Do)
	}
}

func homeListGroup(c *ui.Context, key, title string, body func()) {
	ui.Column(c).Key(key).Gap(kit.S2).Children(func() {
		kit.Section(c, title)
		ui.Column(c).Radius(kit.R12).Background(kit.CardBg).Border(kit.Hair, kit.Line).Children(body)
	})
}

func homeListRow(c *ui.Context, key string, body func()) {
	ui.Row(c).Key(key).Gap(kit.S4).AlignItems(ui.Center).Padding(kit.S3, kit.S4).BorderColor(kit.Line).BorderWidth(0, 0, kit.Hair, 0).Children(body)
}

// drawHome 按方案画首页（v 为空时 B）。
func drawHome(c *ui.Context, v string, m *HomeModel) {
	switch v {
	case "A":
		homeVariantA(c, m)
	case "C":
		homeVariantC(c, m)
	default:
		homeVariantB(c, m)
	}
}

// homeEntryInk：有 Hint（现在还开始不了）时入口名字变淡。
func homeEntryInk(e HomeEntry) ui.Color {
	if e.Hint != "" {
		return kit.Ink2
	}
	return kit.Ink
}
