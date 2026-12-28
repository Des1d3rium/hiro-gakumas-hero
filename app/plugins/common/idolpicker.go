package common

import (
	"context"
	"sort"
	"strings"

	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// IdolItem 是一张扫描到的偶像卡（info idols 的一行）。
type IdolItem struct {
	ID     string `json:"id"`
	Name   string `json:"name"`
	Rarity string `json:"rarity"`
	// Idol 是扫描读到的偶像名（日文原文，不带【称号】）：偶像之路在列表页按这个名字找路线（CodeRabbit #122）
	Idol string `json:"idol"`
	Plan string `json:"plan"` // sense / logic / anomaly（感性 / 理性 / 非凡）
}

// BareIdol 是这张卡的偶像名（偶像之路用）：有扫描读到的就用它，没有从「【称号】偶像名」里去掉称号。
func (it IdolItem) BareIdol() string {
	if it.Idol != "" {
		return it.Idol
	}
	if i := strings.LastIndex(it.Name, "】"); i >= 0 {
		return strings.TrimSpace(it.Name[i+len("】"):])
	}
	return it.Name
}

// IdolPicker 是「选一张偶像卡」：读 info idols（扫描到的），筛选、点选。开局页和编成方案页共用。
type IdolPicker struct {
	Query   string
	Items   []IdolItem
	Chosen  IdolItem // Name 是点选时显示的名字（资料库的中文名）
	loaded  bool
	loading bool
	loadErr string       // 读取偶像卡失败的原因（和「还没扫描过」分开，#121 review）
	avatars AvatarFilter // 有哪几位偶像、头像
	board   boardFilter  // 网格的筛选（画法见 idolboard.go）
}

// Reload 让下次画时重读列表（扫完偶像卡之后）。
func (p *IdolPicker) Reload() { p.loaded = false }

func (p *IdolPicker) load(h plugin.Host) {
	if p.loaded {
		return
	}
	p.loaded, p.loading = true, true
	h.Go(func() func() {
		var d struct {
			Items []IdolItem `json:"items"`
		}
		r := h.Call(context.Background(), []string{"info", "idols"})
		why := ""
		if !r.OK {
			why = "读取失败"
			if r.Error != nil && r.Error.Message != "" {
				why = r.Error.Message
			}
		} else if err := r.Decode(&d); err != nil {
			why = "解析失败：" + err.Error()
		}
		return func() { p.Items, p.loadErr, p.loading = d.Items, why, false }
	})
}

// ChosenName 是选中那张现在的显示名（换了语言也跟着变）。
func (p *IdolPicker) ChosenName(h plugin.Host) string {
	return Shared.Name(h, p.Chosen.ID, p.Chosen.Name)
}

// search 是搜索框筛过、按稀有度排好的卡（keep 是另外的筛选）和它们的资料库条目。
// 名字取资料库的中文名（info idols 的 name 是扫描读到的日文原文）；筛选时中日文都认。
func (p *IdolPicker) search(h plugin.Host, keep func(IdolItem) bool) ([]IdolItem, map[string]*Entry) {
	ids := make([]string, len(p.Items))
	for i, it := range p.Items {
		ids[i] = it.ID
	}
	cat, q := Shared.Lookup(h, ids...), strings.TrimSpace(p.Query)
	list := make([]IdolItem, 0, len(p.Items))
	for _, it := range p.Items {
		if keep(it) && (q == "" || strings.Contains(it.Name, q) || strings.Contains(entryName(cat, it), q) || strings.Contains(it.ID, q)) {
			list = append(list, it)
		}
	}
	sort.SliceStable(list, func(i, j int) bool { return rarityRank(list[i].Rarity) < rarityRank(list[j].Rarity) })
	return list, cat
}

// choose 选中一张：label 是显示名（资料库的中文名）。
func (p *IdolPicker) choose(it IdolItem, label string) {
	p.Chosen = it
	p.Chosen.Idol = it.BareIdol() // 换成中文显示名前先记下游戏里的偶像名（偶像之路按它在列表页找，CodeRabbit #122）
	p.Chosen.Name = label
}

func rarityRank(r string) int {
	switch r {
	case "SSR":
		return 0
	case "SR":
		return 1
	case "R":
		return 2
	}
	return 3
}
