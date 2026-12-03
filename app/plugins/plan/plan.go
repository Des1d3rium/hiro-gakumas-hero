// Package plan 是内置的「编成方案」插件：对话里的编成卡、编成方案页（出方案、看差在哪、写进游戏）、方案摘要上下文。
package plan

import (
	"context"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/labels"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
)

// Summary 是 plan formation / plan show 的返回（只取界面用到的）。
type Summary struct {
	Created  string `json:"created"`
	Mode     string `json:"mode"` // 方案是给哪个模式出的：hajime / nia / hif（旧方案没有）
	MainAttr string `json:"main_attr"`
	Idol     struct {
		ID   string `json:"id"`
		Name string `json:"name"`
	} `json:"idol"`
	Support struct {
		Set   *int   `json:"set"`
		Error string `json:"error"`
		Own   []struct {
			ID         string   `json:"id"`
			Name       string   `json:"name"`
			Attr       string   `json:"attr"`
			Level      *int     `json:"level"`
			LevelNow   *int     `json:"level_now"`   // 推荐率选法：现在的等级（新方案同 Level；旧方案的 Level 是能升到的等级）
			LevelReach *int     `json:"level_reach"` // 推荐率选法：不用重复卡能升到的等级
			Why        []string `json:"why"`
			Share      *float64 `json:"share"`
			SPAttrs    []string `json:"sp_attrs"`
			SwappedIn  bool     `json:"swapped_in"`
		} `json:"own"`
		// 按排行榜推荐率排 + SP 卡数量（method = "rate"，11-27 用户）；"value" = 旧的按估值选
		Method      string         `json:"method"`
		ShareSource string         `json:"share_source"`
		SubAttr     string         `json:"sub_attr"`
		SPCards     map[string]int `json:"sp_cards"`
		SPNeed      map[string]int `json:"sp_need"`
		Shortages   []string       `json:"shortages"`
		Missing     []struct {
			ID        string   `json:"id"`
			Name      string   `json:"name"`
			Attr      string   `json:"attr"`
			Share     float64  `json:"share"`
			SPAttrs   []string `json:"sp_attrs"`
			Have      *int     `json:"have"`
			Reach     *int     `json:"reach"` // 不用重复卡能升到的等级
			Full      *int     `json:"full"`
			Instead   string   `json:"instead"`
			InsteadID string   `json:"instead_id"`
		} `json:"missing"`
		Rental *struct {
			ID        string `json:"id"`
			Name      string `json:"name"`
			Attr      string `json:"attr"`
			Estimated bool   `json:"estimated"`
		} `json:"rental"`
	} `json:"support"`
	Memory struct {
		Set    *int   `json:"set"`
		Error  string `json:"error"`
		Chosen []struct {
			CardID  string   `json:"card_id"`
			Name    string   `json:"name"`
			Upgrade int      `json:"upgrade"`
			Timing  string   `json:"timing"`
			Share   *float64 `json:"share"`
			// 没强化打折后按多少算；Ranked = 使用率够格（不够的按流派表补位）
			ShareEff *float64 `json:"share_eff"`
			Ranked   bool     `json:"ranked"`
			Why      []string `json:"why"` // 按使用率排时第一条是排行榜理由（使用率 / 没强化打折 / 中间入手）
		} `json:"chosen"`
		// 按排行榜使用率排（method = "rate"，12-01 用户：回忆也像支援卡一样排、说还差哪些）；"value" = 旧的按估值选
		Method      string    `json:"method"`
		ShareSource string    `json:"share_source"`
		Missing     []memMiss `json:"missing"`
		// 库存可疑 / 卡名读不出的记录数、库存扫描没读完：「库存没有」的卡可能其实有
		Unsure         int  `json:"unsure"`
		ScanIncomplete bool `json:"scan_incomplete"`
	} `json:"memory"`
	Notes []string `json:"notes"`
}

// memMiss 是一张缺的回忆（formation.missing_memories）：使用率前排、库存没有或你的那份不够好（没强化 / 中间试验后才入手）。
type memMiss struct {
	ID    string  `json:"card_id"`
	Name  string  `json:"name"`
	Share float64 `json:"share"`
	Have  *struct {
		Count int `json:"count"`
	} `json:"have"` // nil = 库存没有
	Why []string `json:"why"`
	// 拿到它时放哪：已在方案里（换成更好的一份）/ 放进空位 / 顶替 Instead / 只拿到它一张时顶替 AloneInstead / 都不是 = 排不进
	InPlan         bool   `json:"in_plan"`
	FillsEmpty     bool   `json:"fills_empty"`
	Instead        string `json:"instead"`
	InsteadID      string `json:"instead_id"`
	AloneFills     bool   `json:"alone_fills_empty"` // 空位被更高的缺卡占了，只拿到它一张时放进空位
	AloneInstead   string `json:"alone_instead"`
	AloneInsteadID string `json:"alone_instead_id"`
}

// memDest 是缺的回忆拿到后放哪（同 formation_plan._missing_dest），顶替的卡用中文名。
func memDest(m memMiss, zh func(id, ja string) string) string {
	switch {
	case m.InPlan:
		return "已在方案里，换成更好的一份"
	case m.FillsEmpty:
		return "拿到就放进空位"
	case m.Instead != "":
		return "现在顶替它的：" + zh(m.InsteadID, m.Instead)
	case m.AloneFills:
		return "只拿到它时放进空位（上面几张也拿到的话排不进）"
	case m.AloneInstead != "":
		return "只拿到它时顶替：" + zh(m.AloneInsteadID, m.AloneInstead) + "（上面几张也拿到的话排不进）"
	}
	return "比方案里的卡使用率都低，拿到也排不进"
}

// memShare 是编成页回忆行的使用率：排行外 / 太低按流派表补位 / 没强化打折后按多少算都写明
// （方案按打折后的权重排，只写原始使用率会看到「65% 排在 50% 后面」）。
func memShare(share, eff *float64, ranked bool) string {
	switch {
	case share == nil:
		return "排行榜里没有"
	case !ranked:
		return fmt.Sprintf("使用率 %.1f%%（太低，按流派表补位）", *share*100)
	case eff != nil && *eff < *share-0.005:
		return fmt.Sprintf("使用率 %.0f%%（没强化，按 %.0f%% 算）", *share*100, *eff*100)
	}
	return fmt.Sprintf("使用率 %.0f%%", *share*100)
}

// memDoubt 是「库存没有」可能不准的原因（库存没扫完 / 有可疑记录）；没有「库存没有」的卡时不说。
func memDoubt(p *Summary) string {
	none := false
	for _, m := range p.Memory.Missing {
		none = none || m.Have == nil
	}
	if !none {
		return ""
	}
	var why []string
	if p.Memory.ScanIncomplete {
		why = append(why, "回忆库存扫描没读完 / 有漏行（重扫回忆库存）")
	}
	if p.Memory.Unsure > 0 {
		why = append(why, fmt.Sprintf("有 %d 条扫描可疑 / 卡名读不出的记录（可疑的重扫可能读对；卡名读不出的要人在游戏里看一眼）", p.Memory.Unsure))
	}
	if len(why) == 0 {
		return ""
	}
	return "标「没有」的卡可能其实有：" + strings.Join(why, "；") + "。"
}

func decode(s string, v any) error { return json.Unmarshal([]byte(s), v) }

var scenarios = [][2]string{{"hif", "H.I.F"}, {"hajime", "初"}, {"nia", "N.I.A"}}

type state struct {
	plan     *Summary
	loading  bool
	err      string
	noPlan   bool   // 还没生成过方案（CLI 的 no_plan）：画空状态，不当出错（11-30 改后 critique P1）
	genInit  bool   // 「生成设置」已按「没方案」缺省展开过一次：之后刷新、重读都不再动用户的收起（#270 复审）
	cardSeen string // 没方案时对话里出过的方案卡（Created）：每张只触发一次重读，读回来还是 no_plan 也不会每帧重读
	scenario int
	modeSet  bool // 编成页的模式已经按读到的方案定过（或用户自己选过）：不再跟着方案改
	attr     int  // 0 自动 1 Vo 2 Da 3 Vi
	spMain   int  // 主属性 SP 卡至少几张（缺省 2）
	spSub    int  // 副属性 SP 卡至少几张（缺省 1）
	busy     bool
	genOpen  bool   // 「生成设置」展开了（没有方案时自动展开）
	genErr   string // 生成时的错误（编成号写错等）：写在生成按钮旁边，不放页顶
	// 重新出方案时填的编成号（CodeRabbit #88：按钮路径也要能补编成号）；slots 是读过的编成位现状
	supSet, memSet string
	slots          []slotRow
	slotsLoaded    bool
	// 换偶像出方案（11-26 用户：编成方案页没法选偶像，原来只能在对话里说）；和开局页共用选择器
	pick common.IdolPicker
	// 编成登记（我的编成，按模式）和写进游戏时的编成名（11-28）
	reg        map[string]*regSlots
	regLoading map[string]bool
	regErr     map[string]string // 按模式：读失败的原因（编成变了 / 任务结束时清掉重读）
	regGen     int               // 登记清空一次加一：清空前发出的读取回来时丢掉，不把旧数据放回去
	name       string
}

type slotRow struct {
	Mode   string `json:"mode"`
	Kind   string `json:"kind"`
	Set    int    `json:"set"`
	Filled *int   `json:"filled"`
}

// emptySlots 是这个模式下空着的编成号（读过编成位时才有）。
func (s *state) emptySlots(mode, kind string) []int {
	var out []int
	for _, r := range s.slots {
		if r.Mode == mode && r.Kind == kind && r.Filled != nil && *r.Filled == 0 {
			out = append(out, r.Set)
		}
	}
	return out
}

// New 建编成方案插件。
func New() *plugin.Plugin {
	s := &state{scenario: 1, spMain: 2, spSub: 1, reg: map[string]*regSlots{}, regLoading: map[string]bool{}, regErr: map[string]string{}}
	return &plugin.Plugin{
		ID:    "plan",
		Name:  "编成方案",
		Icon:  kit.IcLayers,
		Tools: []string{"plan formation", "plan show", "write-formation", "scan-formations"},
		Commands: []plugin.Command{
			{Name: "编成", Hint: "生成、对比并写入开局编成"},
		},
		Chips: []plugin.Chip{{Label: "/编成", Say: "/编成"}},
		Cards: map[string]plugin.CardView{
			"formation": func(c *ui.Context, h plugin.Host, card plugin.Card) {
				var p Summary
				b, _ := json.Marshal(card["plan"])
				if json.Unmarshal(b, &p) != nil {
					return
				}
				if s.plan != nil && p.Created > s.plan.Created {
					s.plan, s.err = nil, "" // 对话里出了比面板上更新的方案：面板下次重新读（旧卡不动缓存）
				}
				if s.noPlan && p.Created > s.cardSeen { // 面板显示「还没有方案」时对话里生成了一份：重读一次（#270 审查）
					s.cardSeen, s.noPlan = p.Created, false
				}
				kit.Card(c).MaxWidth(620).Children(func() {
					ui.Text(c, "开局编成方案").FontSize(kit.FSmall).FontWeight(600).TextColor(kit.Ink)
					view(c, h, &p, true)
					if kit.Ghost(c, "查看详情与写入 ›").Key("open-plan").Clicked() {
						h.OpenPanel("plan", "")
					}
				})
			},
		},
		Panel: func(c *ui.Context, h plugin.Host, _ string) { s.panel(c, h) },
		OnJobEnd: func(_ plugin.Host, _ string, v *plugin.JobView) {
			if v == nil || v.Job == nil {
				return
			}
			switch v.Job.Kind {
			case "scan-formations", "write-formation":
				s.slotsLoaded = false // 编成位变了：空位重读
				s.reg, s.regErr, s.regLoading = map[string]*regSlots{}, map[string]string{}, map[string]bool{}
				s.regGen++
			case "scan-idols":
				s.pick.Reload()
			}
		},
		ContextTitle: "编成方案",
		Context:      func(ctx context.Context, h plugin.Host) string { return summaryText(ctx, h) },
	}
}

// spTag 是 SP 卡的小标签：「Da SP」，全属性 SP 写「全属性 SP」；不是 SP 卡返回 ""。
func spTag(attrs []string) string {
	if len(attrs) == 0 {
		return ""
	}
	if len(attrs) >= 3 {
		return "全属性 SP"
	}
	var out []string
	for _, a := range attrs {
		out = append(out, labels.Attr(a))
	}
	return strings.Join(out, "/") + " SP"
}

func pill(c *ui.Context, text string, bg, fg ui.Color) {
	ui.Text(c, text).FontSize(kit.FTag).TextColor(kit.InkOf(fg)).Padding(kit.S0, kit.S2).Radius(99).Background(bg).Shrink(0)
}

func intStr(p *int) string {
	if p == nil {
		return "?"
	}
	return fmt.Sprint(*p)
}

// view 画一份方案：偶像和主属性、支援卡（+租借）、回忆，非 compact 时带理由和备注。
func view(c *ui.Context, h plugin.Host, p *Summary, compact bool) {
	var ids []string
	for _, o := range p.Support.Own {
		ids = append(ids, o.ID)
	}
	if p.Support.Rental != nil {
		ids = append(ids, p.Support.Rental.ID)
	}
	for _, m := range p.Memory.Chosen {
		ids = append(ids, m.CardID)
	}
	for _, m := range p.Support.Missing {
		ids = append(ids, m.ID, m.InsteadID)
	}
	for _, m := range p.Memory.Missing {
		ids = append(ids, m.ID, m.InsteadID, m.AloneInsteadID)
	}
	ids = append(ids, p.Idol.ID)
	names := common.Shared.Lookup(h, ids...)
	zh := func(id, ja string) string {
		if e := names[id]; e != nil && e.Name != "" {
			return e.Name
		}
		if ja != "" {
			return ja
		}
		return "?"
	}
	head := zh(p.Idol.ID, p.Idol.Name)
	if p.MainAttr != "" {
		head += " · 主属性 " + labels.Attr(p.MainAttr)
	}
	if p.Support.Set != nil {
		head += " · 支援卡编成 " + intStr(p.Support.Set)
	}
	if p.Memory.Set != nil {
		head += " · 回忆编成 " + intStr(p.Memory.Set)
	}
	ui.Text(c, head).FontSize(kit.FNote).TextColor(kit.Ink2).Wrap()
	// 11-26：编成号没定时开局会失败（「new 开局要编成号」），卡上要先说
	if p.Support.Set == nil || p.Memory.Set == nil {
		ui.Row(c).Gap(kit.S3).Padding(kit.S3, kit.S3).Radius(kit.R8).Background(kit.BadT).Children(func() {
			ui.Text(c, "未指定编成位").FontSize(kit.FNote).FontWeight(600).TextColor(kit.BadInk).Shrink(0)
			ui.Text(c, "尚未指定游戏内编成位，暂无法直接开局。请先在「编成方案」页指定空位后重出方案。").
				FontSize(kit.FNote).TextColor(kit.Ink).Wrap().Shrink(1)
		})
	}
	// 方案自己的备注（「建议手动挑」这类警告）：对话里的卡也显示，原来只在编成页里看得到
	if compact && len(p.Notes) > 0 {
		for i, n := range p.Notes {
			if i == 3 {
				kit.Note(c, fmt.Sprintf("还有 %d 条备注，在编成页里。", len(p.Notes)-3))
				break
			}
			kit.Note(c, "· "+n)
		}
	}
	if compact {
		compactTiles(c, h, p, names, zh)
		return
	}
	kit.Section(c, "支援卡")
	if p.Support.Error != "" {
		ui.Text(c, p.Support.Error).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
	}
	for i, o := range p.Support.Own {
		ui.Row(c).Key(fmt.Sprintf("sup-%d", i)).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
			kit.Thumb(c, common.Shared.Sprite(h, "support-"+o.ID), 28, 28, 6)
			ui.Box(c).Size(7, 7).Radius(4).Background(kit.AttrColor(o.Attr)).Shrink(0)
			ui.Text(c, zh(o.ID, o.Name)).FontSize(kit.FSmall).TextColor(kit.Ink).MaxLines(1).Ellipsis("…").Shrink(1)
			lv := "Lv" + intStr(o.Level)
			now, reach := o.LevelNow, o.LevelReach
			if now == nil {
				now = o.Level
			}
			if reach == nil {
				reach = o.Level // 旧方案：Level 就是能升到的等级
			}
			if now != nil && reach != nil && *now < *reach {
				lv = "Lv" + intStr(now) + "，能升到 " + intStr(reach)
			}
			ui.Text(c, lv).FontSize(kit.FTag).TextColor(kit.Ink3)
			if p.Support.Method == "rate" {
				share := "排行榜里没有"
				if o.Share != nil {
					share = fmt.Sprintf("推荐率 %.0f%%", *o.Share*100)
				}
				ui.Text(c, share).FontSize(kit.FTag).TextColor(kit.Ink2)
				if t := spTag(o.SPAttrs); t != "" {
					pill(c, t, kit.BrandT, kit.WarnInk)
				}
				if o.SwappedIn {
					pill(c, "为补 SP 换上", kit.Surface2, kit.Ink2)
				}
				return
			}
			if !compact && len(o.Why) > 0 {
				ui.Spacer(c)
				ui.Text(c, strings.Join(o.Why, "；")).FontSize(kit.FTag).TextColor(kit.Ink3).MaxLines(1).Ellipsis("…").Shrink(1)
			}
		})
	}
	if r := p.Support.Rental; r != nil {
		ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
			kit.Thumb(c, common.Shared.Sprite(h, "support-"+r.ID), 28, 28, 6)
			name := zh(r.ID, r.Name)
			if r.ID == "" && r.Name == "" {
				name = "开局时按实际列表挑"
			}
			ui.Text(c, "租借："+name).FontSize(kit.FSmall).TextColor(kit.Ink2)
			if r.Estimated {
				ui.Text(c, "估算").FontSize(kit.FTag).TextColor(kit.Ink3)
			}
		})
	}
	if p.Support.Method == "rate" {
		var have []string
		for _, a := range []string{p.MainAttr, p.Support.SubAttr} {
			if n, ok := p.Support.SPNeed[a]; ok {
				have = append(have, fmt.Sprintf("%s SP 卡 %d / %d", labels.Attr(a), p.Support.SPCards[a], n))
			}
		}
		if len(have) > 0 {
			kit.Note(c, strings.Join(have, " · ")+"（全属性 SP 两边都算）")
		}
		for _, x := range p.Support.Shortages {
			ui.Text(c, x).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
		}
		if p.Support.ShareSource != "" {
			kit.Note(c, "推荐率来自"+p.Support.ShareSource+"：按推荐率排、取前 5 张，SP 卡不够时把排名靠后的换成 SP 卡。")
		}
		if len(p.Support.Missing) > 0 {
			kit.Section(c, "缺的卡")
			kit.Note(c, "推荐率高、你没有或要重复卡突破才升得上去的支援卡（光是等级低、升级就够的不算）。")
			for i, m := range p.Support.Missing {
				ui.Row(c).Key(fmt.Sprintf("miss-%d", i)).Gap(kit.S3).AlignItems(ui.Center).Wrap().Children(func() {
					kit.Thumb(c, common.Shared.Sprite(h, "support-"+m.ID), 28, 28, 6)
					ui.Box(c).Size(7, 7).Radius(4).Background(kit.AttrColor(m.Attr)).Shrink(0)
					ui.Text(c, zh(m.ID, m.Name)).FontSize(kit.FSmall).TextColor(kit.Ink).MaxLines(1).Ellipsis("…").Shrink(1)
					ui.Text(c, fmt.Sprintf("推荐率 %.0f%%", m.Share*100)).FontSize(kit.FTag).TextColor(kit.Ink2)
					if t := spTag(m.SPAttrs); t != "" {
						pill(c, t, kit.BrandT, kit.WarnInk)
					}
					if m.Have != nil {
						pill(c, "有，现在最高只能到 Lv"+intStr(m.Reach)+"/"+intStr(m.Full)+"（要重复卡突破）", kit.Surface2, kit.Ink2)
					} else {
						pill(c, "没有", kit.BadT, kit.Bad)
					}
					if m.Instead != "" {
						ui.Text(c, "现在顶替它的："+zh(m.InsteadID, m.Instead)).FontSize(kit.FTag).TextColor(kit.Ink3) // 中文名优先（CodeRabbit #214）
					}
				})
			}
		}
	}
	kit.Section(c, "回忆")
	if p.Memory.Error != "" {
		ui.Text(c, p.Memory.Error).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
	}
	for i, m := range p.Memory.Chosen {
		ui.Row(c).Key(fmt.Sprintf("mem-%d", i)).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
			ui.Text(c, labels.Timing(m.Timing)).FontSize(kit.FTag).TextColor(kit.Ink2).Padding(kit.S0, kit.S2).Radius(5).Background(kit.Surface2)
			name := common.Shared.Name(h, m.CardID, m.Name)
			if m.Upgrade > 0 {
				name += strings.Repeat("+", m.Upgrade)
			}
			ui.Text(c, name).FontSize(kit.FSmall).TextColor(kit.Ink).MaxLines(1).Ellipsis("…").Shrink(1)
			if p.Memory.Method == "rate" {
				ui.Text(c, memShare(m.Share, m.ShareEff, m.Ranked)).FontSize(kit.FTag).TextColor(kit.Ink2)
			}
		})
	}
	if p.Memory.Method == "rate" && p.Memory.ShareSource != "" {
		kit.Note(c, "使用率来自"+p.Memory.ShareSource+"：按使用率排，没强化（前排多半强化过）/ 中间试验后才入手的往后放。")
	}
	if len(p.Memory.Missing) > 0 { // 方案出错（一张能用的都没有）时也列：这时最需要知道缺什么
		kit.Section(c, "缺的回忆")
		kit.Note(c, "使用率高、你没有或你的那份不够好（没强化 / 中间试验后才入手）的回忆。")
		if d := memDoubt(p); d != "" {
			ui.Text(c, d).FontSize(kit.FNote).TextColor(kit.WarnInk).Wrap()
		}
		for i, m := range p.Memory.Missing {
			ui.Row(c).Key(fmt.Sprintf("memmiss-%d", i)).Gap(kit.S3).AlignItems(ui.Center).Wrap().Children(func() {
				if e := names[m.ID]; e != nil && e.Asset != "" {
					kit.Thumb(c, common.Shared.Sprite(h, e.Asset), 28, 28, 6)
				}
				ui.Text(c, zh(m.ID, m.Name)).FontSize(kit.FSmall).TextColor(kit.Ink).MaxLines(1).Ellipsis("…").Shrink(1)
				ui.Text(c, fmt.Sprintf("使用率 %.0f%%", m.Share*100)).FontSize(kit.FTag).TextColor(kit.Ink2)
				if m.Have == nil {
					pill(c, "没有", kit.BadT, kit.Bad)
				} else {
					for _, w := range m.Why {
						pill(c, w, kit.Surface2, kit.Ink2)
					}
				}
				ui.Text(c, memDest(m, zh)).FontSize(kit.FTag).TextColor(kit.Ink3)
			})
		}
	}
	if !compact && len(p.Notes) > 0 {
		kit.Section(c, "备注")
		for _, n := range p.Notes {
			kit.Note(c, "· "+n)
		}
	}
}

// compactTiles 是对话里编成方案卡的支援卡 / 回忆：和确认卡同一套小块（kit.Tiles），租借、回忆时机放行尾 tag，
// 回忆按 card_id 取图，鼠标停上去看效果（11-26 真窗口：原来「租借：名字」一行一张、回忆没图标）。
func compactTiles(c *ui.Context, h plugin.Host, p *Summary, names map[string]*common.Entry, zh func(id, ja string) string) {
	if p.Support.Error != "" {
		ui.Text(c, p.Support.Error).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
	}
	var sup []kit.Tile
	for _, o := range p.Support.Own {
		name, lv := zh(o.ID, o.Name), "Lv"+intStr(o.Level)
		sup = append(sup, kit.Tile{Thumb: common.Shared.Sprite(h, "support-"+o.ID), Name: name, Note: lv,
			Tip: common.Tip(names[o.ID], common.Both(name, o.Name), lv, strings.Join(o.Why, "；"))})
	}
	if r := p.Support.Rental; r != nil {
		name := zh(r.ID, r.Name)
		if r.ID == "" && r.Name == "" {
			name = "开局时按实际列表挑"
		}
		t := kit.Tile{Tag: "租借", Name: name, Tip: common.Tip(names[r.ID], common.Both(name, r.Name), "租借：开局时从好友的支援卡里借这一张")}
		if r.ID != "" {
			t.Thumb = common.Shared.Sprite(h, "support-"+r.ID)
		}
		if r.Estimated {
			t.Note = "估算"
		}
		sup = append(sup, t)
	}
	if len(sup) > 0 {
		kit.Tiles(c, "plan-sup", "支援卡", sup)
	}
	if p.Memory.Error != "" {
		ui.Text(c, p.Memory.Error).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
	}
	var mem []kit.Tile
	for _, m := range p.Memory.Chosen {
		plus := strings.Repeat("+", m.Upgrade)
		name := zh(m.CardID, m.Name) + plus
		t := kit.Tile{Tag: labels.Timing(m.Timing), Name: name,
			Tip: common.Tip(names[m.CardID], common.Both(name, m.Name+plus), "用在："+labels.Timing(m.Timing), strings.Join(m.Why, "；"))}
		if e := names[m.CardID]; e != nil && e.Asset != "" {
			t.Thumb = common.Shared.Sprite(h, e.Asset)
		}
		mem = append(mem, t)
	}
	if len(mem) > 0 {
		kit.Tiles(c, "plan-mem", "回忆", mem)
	}
}

func (s *state) load(h plugin.Host) {
	if s.loading {
		return
	}
	s.loading = true
	h.Go(func() func() {
		var p Summary
		r := h.Call(context.Background(), []string{"plan", "show"})
		err := r.Decode(&p)
		return func() {
			s.loading = false
			if !r.OK && r.Error != nil && r.Error.Code == "no_plan" {
				if !s.genInit {
					s.genOpen, s.genInit = true, true // 没方案时「生成设置」缺省展开（只设一次，用户收起后刷新也不再展开）
				}
				s.err, s.plan, s.noPlan = "", nil, true
				return
			}
			if err != nil {
				s.err, s.noPlan = err.Error(), false
				if r.Error != nil && r.Error.Hint != "" { // 读不出来时 CLI 写了覆盖警告和备份路径，一起给人看（#270 CodeRabbit）
					s.err += "。" + r.Error.Hint
				}
				return
			}
			s.err, s.plan, s.noPlan = "", &p, false
			if !s.modeSet && p.Mode != "" {
				// 模式缺省跟着现在的方案走（自检：原来缺省是初，H.I.F 用户不改就点「重新生成」会出一份初的）
				for i, x := range scenarios {
					if x[0] == p.Mode {
						s.scenario = i
					}
				}
			}
			s.modeSet = true
		}
	})
}

// setInputs 是「重新生成」里的两个编成号输入；读过编成位时列出空着的号，点一下就填。
func (s *state) setInputs(c *ui.Context, h plugin.Host) {
	if !s.slotsLoaded {
		s.slotsLoaded = true
		h.Go(func() func() {
			var d struct {
				Items []slotRow `json:"items"`
			}
			_ = h.Call(context.Background(), []string{"info", "formations"}).Decode(&d)
			return func() { s.slots = d.Items }
		})
	}
	if s.plan != nil && s.supSet == "" && s.plan.Support.Set != nil {
		s.supSet = strconv.Itoa(*s.plan.Support.Set)
	}
	if s.plan != nil && s.memSet == "" && s.plan.Memory.Set != nil {
		s.memSet = strconv.Itoa(*s.plan.Memory.Set)
	}
	mode := scenarios[s.scenario][0]
	for _, k := range []struct {
		kind, name string
		v          *string
	}{{"support", "支援卡", &s.supSet}, {"memory", "回忆", &s.memSet}} {
		ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Wrap().Children(func() {
			ui.Text(c, k.name+"编成号").FontSize(kit.FSmall).TextColor(kit.Ink2).Width(84)
			ui.TextInput(c, k.v).Placeholder("不填").FontSize(kit.FSmall).Width(72).Label(k.name + "编成号")
			for _, n := range s.emptySlots(mode, k.kind) {
				label := fmt.Sprintf("用%s编成 %d", k.name, n)
				if ui.Button(c, fmt.Sprintf("%d 空着", n)).Key(label).Label(label).FontSize(kit.FLabel).Padding(kit.S0, kit.S3).Radius(99).
					TextColor(kit.Ink2).Border(kit.Hair, kit.Line).Clicked() {
					*k.v = strconv.Itoa(n)
				}
			}
		})
	}
	if len(s.slots) == 0 {
		kit.Note(c, "尚无编成位记录，请先点击下方「读取编成位」。")
	}
}

func (s *state) panel(c *ui.Context, h plugin.Host) {
	if s.plan == nil && s.err == "" && !s.noPlan {
		s.load(h)
	}
	// 顺序（11-30 critique：看方案、生成、写入三件事平铺，模式在最下面、主按钮首屏看不到）：
	// 模式 → 当前方案 + 写入游戏（或空状态 / 出错）→ 生成（参数收进「生成设置」）→ 游戏里的编成位
	names := make([]string, len(scenarios))
	for i, x := range scenarios {
		names[i] = x[1]
	}
	kit.Section(c, "模式")
	before := s.scenario
	ui.Segmented(c, &s.scenario, names...)
	if s.scenario != before {
		s.modeSet = true
	}
	kit.Note(c, "初、N.I.A、H.I.F 的编成分开保存。按所选模式的排行榜推荐率生成方案，并写入该模式的编成。")
	sc := scenarios[s.scenario][0]
	switch {
	case s.err != "": // 读出错优先显示（#270 审查）
		kit.Callout(c, "plan-err", kit.CalloutBad, "没读到编成方案", s.err, false, kit.Act{Label: "再读一次", Do: func() {
			s.err = ""
			s.load(h)
		}})
	case s.noPlan: // 还没生成过：说清楚下一步，主按钮是下面的「生成方案」（不在这里再放一个橙色按钮）
		kit.EmptyState(c, "plan-empty", "还没有编成方案", "选一张偶像卡，点下面的「生成方案」：按排行榜推荐率配好支援卡和回忆，再写入游戏。")
		if kit.Ghost(c, "刷新").Key("plan-reload-empty").Clicked() { // 在对话里生成过：点一下读回来
			s.noPlan = false
			s.load(h)
		}
	case s.plan != nil:
		view(c, h, s.plan, false)
		ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
			if s.plan.Created != "" {
				kit.Note(c, "生成时间 "+s.plan.Created)
			}
			if kit.Ghost(c, "刷新").Key("plan-reload").Clicked() {
				s.err = ""
				s.load(h)
			}
		})
		s.writeBlock(c, h, sc) // 有方案时下一步就是写入：紧跟在方案下面，不放页底（11-30 改后 critique P1）
	}
	has := s.plan != nil
	kit.Section(c, map[bool]string{true: "重新生成方案", false: "生成编成方案"}[has])
	s.pick.Draw(c, h, "plan")
	idol := s.pick.Chosen.ID
	if idol == "" && s.plan != nil {
		idol = s.plan.Idol.ID
		if idol != "" {
			kit.Note(c, "未选择时沿用当前方案偶像。")
		}
	}
	kit.Disclosure(c, "plan-gen", "生成设置", s.genSummary(), &s.genOpen, func() {
		ui.Column(c).Gap(kit.S3).Padding(kit.S2, 0, 0, 0).Children(func() {
			ui.Segmented(c, &s.attr, "主属性自动", "Vo", "Da", "Vi")
			ui.Row(c).Gap(kit.S4).AlignItems(ui.Center).Wrap().Children(func() {
				ui.Text(c, "SP 卡至少：主属性").FontSize(kit.FSmall).TextColor(kit.Ink2)
				ui.Segmented(c, &s.spMain, "0", "1", "2", "3", "4")
				ui.Text(c, "副属性").FontSize(kit.FSmall).TextColor(kit.Ink2)
				ui.Segmented(c, &s.spSub, "0", "1", "2", "3")
			})
			kit.Note(c, "全属性 SP 的卡主、副属性各算一张。有排行榜推荐率的模式才按这个选，没有时照旧按估值。")
			s.setInputs(c, h)
		})
	})
	// 没方案时「生成方案」是主按钮；有方案时主按钮让给「写入游戏」，这里降成描边
	ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Wrap().Children(func() {
		label := map[bool]string{true: "重新生成", false: "生成方案"}[has]
		off := s.busy || idol == ""
		var b ui.Element
		if has {
			b = kit.Secondary(c, label).Disabled(off)
		} else {
			b = kit.PrimaryOff(c, label, off)
		}
		if b.Clicked() && !off {
			s.genErr = ""
			args := []string{"plan", "formation", "--idol", idol, "--mode", scenarios[s.scenario][0],
				"--sp-main", strconv.Itoa(s.spMain), "--sp-sub", strconv.Itoa(s.spSub)}
			if s.attr > 0 {
				args = append(args, "--main-attr", []string{"", "Vo", "Da", "Vi"}[s.attr])
			}
			for _, x := range [][2]string{{"--support-set", s.supSet}, {"--memory-set", s.memSet}} {
				if n, err := strconv.Atoi(strings.TrimSpace(x[1])); err == nil && n > 0 {
					args = append(args, x[0], strconv.Itoa(n))
				} else if strings.TrimSpace(x[1]) != "" {
					s.genErr, s.genOpen = "编成号需填写数字："+x[1], true
					return
				}
			}
			s.busy = true
			h.Go(func() func() {
				r := h.Call(context.Background(), args)
				return func() {
					s.busy = false
					if !r.OK && r.Error != nil {
						s.genErr = r.Error.Message
						return
					}
					s.load(h)
				}
			})
		}
		switch {
		case s.busy:
			kit.Loading(c, "正在生成方案…")
		case idol == "":
			kit.Note(c, "先在上面选一张偶像卡")
		}
	})
	if s.genErr != "" {
		ui.Text(c, s.genErr).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
	}
	kit.Section(c, "游戏里的编成位（"+scenarios[s.scenario][1]+"）")
	if kit.Secondary(c, "读取编成位").Tooltip("仅读取游戏内编成位，不修改数据").AlignSelf(ui.Start).Clicked() {
		h.RunArgs("读取 "+scenarios[s.scenario][1]+" 编成位", []string{"run", "start", "scan-formations", "--scenario", sc})
	}
	s.mySlots(c, h, sc, scenarios[s.scenario][1])
}

// writeBlock 是方案下面的「写入游戏」：对比差异、写入（主按钮）、编成名。只在有方案时画。
func (s *state) writeBlock(c *ui.Context, h plugin.Host, sc string) {
	name := scenarios[s.scenario][1]
	ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Wrap().Key("plan-write").Children(func() {
		if kit.Primary(c, "写入游戏").Tooltip("将当前方案写入"+name+"的编成位").Disabled(CheckName(s.name) != "").Clicked() && CheckName(s.name) == "" {
			args := []string{"run", "start", "write-formation", "--scenario", sc}
			if n := strings.TrimSpace(s.name); n != "" {
				args = append(args, "--name="+n) // 一个参数：「-」开头的名字不会被 argparse 当成选项（#213 review）
			}
			h.RunArgs("写入 "+name+" 编成", args)
		}
		if kit.Secondary(c, "对比差异").Tooltip("仅对比当前方案与游戏编成差异，不修改数据").Clicked() {
			h.RunArgs("对比 "+name+" 编成差异", []string{"run", "start", "write-formation", "--scenario", sc, "--dry-run"})
		}
	})
	ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Wrap().Key("plan-name").Children(func() {
		ui.Text(c, "编成名").FontSize(kit.FSmall).TextColor(kit.Ink2).Width(84)
		ui.TextInput(c, &s.name).Placeholder("留空自动命名，如 Hiro HIF Da").FontSize(kit.FSmall).Width(260).Label("编成名")
	})
	if why := CheckName(s.name); why != "" {
		ui.Text(c, why).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
	}
	kit.Note(c, "写入后同时修改游戏内编成名（仅限英文、数字、空格，最多 14 字；填 off 不改名）。")
}

// genSummary 是「生成设置」收起时写在标题后面的一句（主属性、SP、编成号）。
func (s *state) genSummary() string {
	parts := []string{[]string{"主属性自动", "主属性 Vo", "主属性 Da", "主属性 Vi"}[s.attr]}
	if s.spMain > 0 || s.spSub > 0 {
		parts = append(parts, fmt.Sprintf("SP 至少 %d / %d", s.spMain, s.spSub))
	}
	if s.supSet != "" || s.memSet != "" {
		parts = append(parts, "编成号 "+strings.TrimSpace(s.supSet+" / "+s.memSet))
	}
	return strings.Join(parts, " · ")
}

func summaryText(ctx context.Context, h plugin.Host) string {
	var p Summary
	r := h.Call(ctx, []string{"plan", "show"})
	if err := r.Decode(&p); err != nil {
		if r.Error != nil && r.Error.Code != "no_plan" { // 读不出来不是「没方案」：别让 AI 引导重新生成把它覆盖掉（#270 复审）
			msg := "编成方案读不出来：" + r.Error.Message
			if r.Error.Hint != "" {
				msg += "（" + r.Error.Hint + "）"
			}
			return msg + "。"
		}
		return "还没有编成方案。"
	}
	if p.Idol.ID == "" && p.Idol.Name == "" {
		return "还没有编成方案。"
	}
	name := p.Idol.Name
	if e := common.Shared.Get(h, p.Idol.ID); e != nil && e.Name != "" {
		name = e.Name
	}
	parts := []string{"偶像 " + name}
	if p.MainAttr != "" {
		parts = append(parts, "主属性 "+labels.Attr(p.MainAttr))
	}
	if p.Support.Set != nil {
		parts = append(parts, "支援卡编成 "+intStr(p.Support.Set))
	}
	if p.Memory.Set != nil {
		parts = append(parts, "回忆编成 "+intStr(p.Memory.Set))
	}
	out := strings.Join(parts, "，")
	if len(p.Created) >= 10 {
		out += "（" + p.Created[5:10] + " 出的）"
	}
	return out
}
