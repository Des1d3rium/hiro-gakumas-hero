package shell

import (
	"time"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// 页面上发起任务到能不能开始之间的这一段（12-27 用户：「全自动」档确认框闪一下再自己关掉）：后台要读编成、检查考试出牌算法，
// 要几秒到几十秒。这期间不弹确认框，只在「开始」上面写「正在准备开局…」、能取消；检查完再按权限档直接开始或弹确认框，
// 没通过写明原因、能重试。取消以后不管后台什么时候返回，都只退掉待确认记录，不会再开。

// prep 是正在准备（或准备没通过、等玩家看原因）的一次发起。
type prep struct {
	label     string
	args      []string
	message   *Message
	card      plugin.Card // 后台给出待确认记录以后才有
	cancelled bool
	err       string // 没通过的原因；空 = 还在准备
}

// examCheck 是确认卡上「考试出牌算法会降级」的说明（检查完才有）。
type examCheck struct{ text string }

// prepare 在后台准备一次页面发起；done 同 runArgsIn。
func (a *App) prepare(t *Thread, label string, args []string, done func(ok bool), finish func(hiroapi.Result)) {
	p := &prep{label: label, args: args}
	kept := a.preps[:0]
	for _, x := range a.preps { // 又发起了一次：上次没通过的原因不用留着
		if x.err == "" {
			kept = append(kept, x)
		}
	}
	a.preps = append(kept, p)
	show := func(pending hiroapi.Pending) {
		p.card = ConfirmCard(pending) // 先记到 p 上再加进记录：加进去时会按权限档自动开始，准备中的要拦住
		p.message = a.addTo(t, "agent", "", []plugin.Card{p.card})
	}
	a.d.Run.Go(func() func() {
		r := a.d.PreviewStart(a.ctx, args, func(pending hiroapi.Pending) {
			a.d.Run.Post(func() {
				show(pending)
				if p.cancelled {
					a.resolve(p.message, p.card, "cancel")
				}
			})
		})
		a.d.Run.Post(func() { // 和上面的 Post 排同一个队，保证先处理中间帧
			a.settlePrep(p, r, show, finish, done)
		})
		return nil
	})
}

// settlePrep 处理准备的结果。
func (a *App) settlePrep(p *prep, r hiroapi.Result, show func(hiroapi.Pending), finish func(hiroapi.Result), done func(bool)) {
	report := func(ok bool) {
		if done != nil {
			done(ok)
		}
	}
	if p.card != nil && p.card["status"] == "cancelled" {
		p.cancelled = true // 别的确认框点完时顺带取消了它（cancelStalePages）
	}
	if p.cancelled {
		if p.card == nil && r.Pending != nil { // 没有中间帧：到这里才知道记录编号，退掉它
			show(*r.Pending)
			a.resolve(p.message, p.card, "cancel")
		}
		a.dropPrep(p)
		report(false)
		return
	}
	if p.card == nil { // 没有中间帧（检查结果已缓存、不用检查，或还没到检查就出错）：结果直接做成卡
		a.dropPrep(p)
		finish(r)
		return
	}
	var data struct {
		Warning *string `json:"exam_warning"`
	}
	ready := r.OK && r.Decode(&data) == nil && data.Warning != nil
	switch {
	case !ready:
		p.err = "考试出牌算法检查未完成"
		if r.Error != nil && r.Error.Message != "" {
			p.err = r.Error.Message
		}
		a.resolve(p.message, p.card, "cancel")
	case !a.waiting(p.card):
		p.err = "准备用时过长，待确认记录已过期"
		p.card["status"] = "cancelled"
	default:
		a.dropPrep(p)
		if *data.Warning != "" {
			p.card["examCheck"] = examCheck{text: *data.Warning}
		}
		a.autoStart(p.message, p.card)
		if p.card["auto"] != nil && *data.Warning != "" { // 直接开始了、没有确认框可看：用提示条说算法降级了
			a.toasts = append(a.toasts, ui.Toast{Title: *data.Warning, Type: "warning", Timeout: 15 * time.Second})
		}
	}
	report(ready)
}

func (a *App) cancelPrep(p *prep) {
	p.cancelled = true
	if p.card != nil {
		a.resolve(p.message, p.card, "cancel")
	}
}

func (a *App) dropPrep(p *prep) {
	for i, x := range a.preps {
		if x == p {
			a.preps = append(a.preps[:i:i], a.preps[i+1:]...)
			return
		}
	}
}

// preparing 是这张确认卡还在准备：不弹确认框、不能确认。
func (a *App) preparing(card plugin.Card) bool {
	id, ok := pendingOf(card)
	if !ok {
		return false
	}
	for _, p := range a.preps {
		if p.card == nil {
			continue
		}
		if x, _ := pendingOf(p.card); x.ID == id.ID {
			return true
		}
	}
	return false
}

// prepWaiting 是有没有发起还在准备（没取消、没出结果）。
func (a *App) prepWaiting() bool {
	for _, p := range a.preps {
		if !p.cancelled && p.err == "" {
			return true
		}
	}
	return false
}

// prepBar 画正在准备 / 准备没通过的那几条，贴在页面底部「开始」上面。
func (a *App) prepBar(c *ui.Context) {
	for _, p := range append([]*prep(nil), a.preps...) {
		if p.cancelled {
			continue
		}
		ui.Column(c).Key("prep-"+p.label).Shrink(0).FillWidth().AlignItems(ui.Center).Padding(kit.S3, kit.S7).Background(kit.Bg).
			BorderColor(kit.Line).BorderWidth(kit.Hair, 0, 0, 0).Children(func() {
			ui.Column(c).FillWidth().MaxWidth(PageWideMaxWidth).Children(func() {
				if p.err != "" {
					kit.Callout(c, "prep-failed", kit.CalloutBad, "开局准备未完成", p.label+"："+p.err, false,
						kit.Act{Label: "重试", Do: func() { a.dropPrep(p); a.runArgsIn(a.pages, p.label, p.args, nil) }},
						kit.Act{Label: "关闭", Do: func() { a.dropPrep(p) }})
					return
				}
				ui.Row(c).Gap(kit.S4).AlignItems(ui.Center).Children(func() {
					kit.Loading(c, prepTitle(p.args))
					ui.Text(c, p.label).FontSize(kit.FNote).TextColor(kit.Ink2).MaxLines(1).Ellipsis("…").Shrink(1)
					ui.Spacer(c)
					if kit.Secondary(c, "取消").Key("prep-cancel").Label("取消准备").Clicked() {
						a.cancelPrep(p)
					}
				})
			})
		})
	}
}

func prepTitle(args []string) string {
	if len(args) > 2 {
		switch args[2] {
		case "hif", "hajime", "nia", "tower", "tops":
			return "正在准备开局…"
		}
	}
	return "正在准备任务…"
}
