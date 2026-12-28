package common

import (
	"fmt"
	"sort"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// 开局页的选偶像卡（12-27 用户：要像游戏里一样能按偶像筛选，保留搜索）：头像单选、搜索、稀有度 / 流派、可滚动的卡面网格。
// 编成方案页照旧用 IdolPicker.Draw。

// boardFilter 是开局页网格的筛选（空 = 不限）。
type boardFilter struct {
	who, rarity, plan string
	grid              ui.GridState
}

// Character 是扫描到的一位偶像。
type Character struct {
	Key  string
	Name string // 资料库的中文名（查不到用扫描读到的）
	Idol string // 游戏里的偶像名（日文；偶像之路按它找路线）
	Art  string // 头像
}

// Characters 是扫描到的偶像卡里有哪几位偶像（没读到列表时为空）。
func (p *IdolPicker) Characters(h plugin.Host) []Character {
	p.load(h)
	chars := p.avatars.index(h, p.Items)
	arts := p.avatars.arts(h, chars)
	out := make([]Character, len(chars))
	for i, ch := range chars {
		out[i] = Character{Key: ch.key, Name: ch.name, Idol: ch.ja, Art: arts[i]}
	}
	return out
}

// Ready 是列表能不能用；不能用时在原地写原因（正在读、读失败、还没扫描）。
func (p *IdolPicker) Ready(c *ui.Context, h plugin.Host, key string) bool {
	p.load(h)
	switch {
	case p.loadErr != "":
		kit.Callout(c, key+"-idols-failed", kit.CalloutBad, "读取偶像卡失败", p.loadErr, false, kit.Act{Label: "重试", Do: func() {
			p.loadErr = ""
			p.Reload()
		}})
	case p.loading:
		kit.Note(c, "正在读取偶像卡…")
	case len(p.Items) == 0:
		kit.Note(c, "尚未扫描偶像卡。请在「资料库」中扫描。")
	default:
		return true
	}
	return false
}

// Avatar 是一个能点的头像（筛选、偶像之路选偶像共用）；label 给读屏用，blank 是没有图时圆里写的字（空 = 灰底）。
func Avatar(c *ui.Context, key, label, name, art, blank string, on bool) bool {
	b := ui.ButtonBase(c).Key(key).Label(label).Width(60).Shrink(0).Padding(kit.S1, 0).Radius(kit.R8).Background(ui.Transparent).Border(kit.Hair, ui.Transparent)
	switch {
	case on:
		b = b.Background(kit.BrandT).Border(1.5, kit.Brand)
	case b.Hovered():
		b = b.Background(kit.Surface2)
	}
	return b.Children(func() {
		ui.Column(c).AlignItems(ui.Center).Gap(kit.S0).Children(func() {
			if art == "" && blank != "" {
				ui.Column(c).Size(34, 34).Radius(17).Background(kit.WarnT).Center().Children(func() {
					ui.Text(c, blank).FontSize(kit.FTag).TextColor(kit.Ink2)
				})
			} else {
				kit.Thumb(c, art, 34, 34, 17)
			}
			col := kit.Ink2
			if on {
				col = kit.BrandInk
			}
			ui.Text(c, name).FontSize(kit.FTag).TextColor(kit.InkOf(col)).MaxLines(1).Ellipsis("…")
		})
	}).Clicked()
}

// Board 画选偶像卡；height 是网格的高度，0 = 占满剩下的高度（外面要是定高的）。
func (p *IdolPicker) Board(c *ui.Context, h plugin.Host, height float32) {
	box := ui.Column(c).Key("idol-board").Radius(kit.R12).Border(kit.Hair, kit.Line).Background(kit.CardBg).Clip()
	if height == 0 {
		box = box.Grow(1).Shrink(1)
	}
	box.Children(func() {
		if len(p.Items) == 0 || p.loadErr != "" {
			ui.Column(c).Padding(kit.S5).Children(func() { p.Ready(c, h, "board") })
			return
		}
		f := &p.board
		before := *f
		q := p.Query
		ui.Row(c).Key("board-faces").Gap(kit.S0).Wrap().Shrink(0).Padding(kit.S3).BorderColor(kit.Line).BorderWidth(0, 0, kit.Hair, 0).Children(func() {
			if Avatar(c, "face-all", "筛选：全部偶像", fmt.Sprintf("%d 张", len(p.Items)), "", "全部", f.who == "") {
				f.who = ""
			}
			for _, ch := range p.Characters(h) {
				if Avatar(c, "face-"+ch.Key, "筛选："+ch.Name, ch.Name, ch.Art, "", f.who == ch.Key) {
					f.who = ch.Key
				}
			}
		})
		ui.Row(c).Key("board-filter").Gap(kit.S3).Wrap().Shrink(0).AlignItems(ui.Center).Padding(kit.S3, kit.S4).BorderColor(kit.Line).BorderWidth(0, 0, kit.Hair, 0).Children(func() {
			ui.SearchField(c, &p.Query).Label("搜索偶像或卡名").Placeholder("搜索偶像或卡名").FontSize(kit.FSmall).Grow(1).Basis(150)
			toggle := func(key string, v *string, opts [][2]string) {
				ui.Row(c).Key(key).Gap(kit.S1).Children(func() {
					for _, o := range opts {
						if Chip(c, key+"-"+o[0], o[1], *v == o[0]) {
							if *v == o[0] {
								*v = ""
							} else {
								*v = o[0]
							}
						}
					}
				})
			}
			toggle("rarity", &f.rarity, [][2]string{{"SSR", "SSR"}, {"SR", "SR"}, {"R", "R"}})
			toggle("plan", &f.plan, [][2]string{{"sense", "感性"}, {"logic", "理性"}, {"anomaly", "非凡"}})
		})
		if p.Query != q || f.who != before.who || f.rarity != before.rarity || f.plan != before.plan {
			f.grid.ScrollTo(0, ui.Start)
		}
		list, cat := p.matches(h)
		if len(list) == 0 {
			ui.Column(c).Gap(kit.S2).Padding(kit.S5).Children(func() {
				kit.Note(c, "没有符合条件的偶像卡。")
				if kit.Secondary(c, "清除筛选").Clicked() {
					p.Query, f.who, f.rarity, f.plan = "", "", "", ""
				}
			})
			return
		}
		f.grid.Key = func(i int) any { return list[i].key() }
		g := ui.GridView(c, &f.grid, len(list), 92, 132, func(i int) { p.boardCard(c, h, list[i], cat) }).
			Gap(kit.S3).Padding(kit.S3).KeepScrollbars(true)
		if height > 0 {
			g.Height(height)
		} else {
			g.Grow(1).Shrink(1)
		}
	})
}

// key 分开没有编号的卡（扫描没对上资料库）。
func (it IdolItem) key() string { return it.ID + "|" + it.Name }

// matches 是筛选后的卡（按稀有度；没对上资料库的选不了，放最后），和这些卡的资料库条目。
func (p *IdolPicker) matches(h plugin.Host) ([]IdolItem, map[string]*Entry) {
	f := &p.board
	list, cat := p.search(h, func(it IdolItem) bool {
		return (f.who == "" || CharacterKey(it.ID, it.BareIdol(), p.avatars.names) == f.who) &&
			(f.rarity == "" || it.Rarity == f.rarity) && (f.plan == "" || it.Plan == f.plan)
	})
	sort.SliceStable(list, func(i, j int) bool { return list[i].ID != "" && list[j].ID == "" })
	return list, cat
}

// entryName 是资料库的中文名，没有时用扫描读到的。
func entryName(cat map[string]*Entry, it IdolItem) string {
	if e := cat[it.ID]; e != nil && e.Name != "" {
		return e.Name
	}
	return it.Name
}

func (p *IdolPicker) boardCard(c *ui.Context, h plugin.Host, it IdolItem, cat map[string]*Entry) {
	label := entryName(cat, it)
	art := ""
	if e := cat[it.ID]; e != nil {
		art = Shared.Sprite(h, e.Asset)
	}
	title, chara := SplitIdolName(label)
	if chara == "" {
		title, chara = label, ""
	}
	on := p.Chosen.ID != "" && it.ID == p.Chosen.ID
	tip := label
	if it.ID == "" {
		tip += "：资料库中没有对应的卡，暂不能选择。请更新资料库后重新扫描"
	}
	b := ui.ButtonBase(c).Key("card").Label(label).Tooltip(tip).Grow(1).FillWidth().Padding(kit.S1).Radius(kit.R12).
		Background(kit.CardBg).Border(kit.Hair, kit.Line).Disabled(it.ID == "")
	switch {
	case on:
		b = b.Background(kit.BrandT).Border(2, kit.Brand)
	case b.Hovered():
		b = b.Background(kit.Surface2)
	}
	if b.Children(func() {
		ui.Column(c).FillWidth().AlignItems(ui.Center).Gap(kit.S0).Children(func() {
			kit.Thumb(c, art, 80, 80, kit.R8)
			ui.Text(c, title).FontSize(kit.FNote).TextColor(kit.Ink).MaxLines(1).Ellipsis("…")
			ui.Row(c).Gap(kit.S1).AlignItems(ui.Center).Children(func() {
				ui.Text(c, it.Rarity).FontSize(kit.FMicro).FontWeight(700).TextColor(kit.BrandInk).Shrink(0)
				if chara != "" {
					ui.Text(c, chara).FontSize(kit.FTag).TextColor(kit.Ink3).MaxLines(1).Ellipsis("…").Shrink(1)
				}
			})
		})
	}).Clicked() {
		p.choose(it, label)
	}
}

// ChosenArt 是选中那张的小图。
func (p *IdolPicker) ChosenArt(h plugin.Host) string {
	if e := Shared.Get(h, p.Chosen.ID); e != nil {
		return Shared.Sprite(h, e.Asset)
	}
	return ""
}
