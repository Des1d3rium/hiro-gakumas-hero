package shell

import (
	"fmt"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/labels"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// 新对话页：问候、偶像卡面、Vo / Da / Vi 点缀、居中的输入框和几张引导卡。发出第一句后变回普通对话。

func (a *App) welcomeMode() bool {
	return !a.busy && (a.cur == nil || len(a.cur.Messages) == 0)
}

// WelcomeTitle 是新对话页的问候语（制作人口吻）。
const WelcomeTitle = "制作人，今天也来培育吧"

func (a *App) welcome(c *ui.Context) {
	starters := a.reg.Starters(a)
	greet := a.reg.Greeting(a)
	art := ""
	for _, s := range starters {
		if s.Art != "" {
			art = s.Art
			break
		}
	}
	_ = art // 卡面只在「开始培育」那张卡上出现一次（11-30 critique P1-2：原来 hero 和卡上各一张）
	ui.Scroll(c).Grow(1).Children(func() {
		ui.Column(c).Fill().MinHeight(560).Justify(ui.Center).AlignItems(ui.Center).Padding(kit.S8, a.chatPad()).Gap(kit.S5).Children(func() {
			hero(c, "")
			ui.Column(c).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
				ui.Text(c, WelcomeTitle).FontSize(kit.FTitle).FontWeight(700).TextColor(kit.Ink)
				sub := "点下面的卡开始，或者在输入框里说要做什么（/ 调用命令）"
				if greet != "" {
					sub = greet
				}
				ui.Text(c, sub).FontSize(kit.FSmall).TextColor(kit.Ink2)
			})
			// 新手不用打字也能用（PRODUCT.md 原则 4）：引导卡在输入框上面；第一张（开始培育）整行宽、带「开始」，另两张并排（1 + 2）
			if len(starters) > 0 {
				ui.Row(c).Width(welcomeWidth).Shrink(1).Gap(kit.S3).Wrap().Children(func() {
					for i, s := range starters {
						a.starterCard(c, i, s, i == 0 && a.live == "") // 任务在跑时开始不了：不给「开始」、不亮橙边
					}
				})
			}
			ui.Column(c).Width(welcomeWidth).Shrink(1).Gap(kit.S3).Children(func() {
				if strings.HasPrefix(a.input, "/") {
					a.palette(c)
				}
				a.inputBox(c)
			})
			ui.Text(c, "/ 命令列表 · ⌘N 新对话").FontSize(kit.FNote).TextColor(kit.Ink3)
		})
	})
}

// welcomeWidth 是新对话页内容的宽（引导卡一行、输入框）；窄窗口时跟着缩。
const welcomeWidth = 680

// hero 是标题上方那块：偶像卡面（圆角、橙色细边），没有卡面时是初星助手的标志（探头的广）；下面一条 Vo / Da / Vi 三色。
func hero(c *ui.Context, art string) {
	ui.Column(c).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
		ui.Box(c).Padding(kit.S0).Radius(26).Background(kit.CardBg).Border(1.5, kit.Brand).Shadow(0, 8, 24, 0, kit.ShadowWarm).Children(func() {
			if b := kit.Bitmap(art); b != nil {
				ui.Image(c, b).Size(84, 84).Fit(ui.Cover).Radius(22)
				return
			}
			kit.Logo(c, 84)
		})
		ui.Row(c).Gap(kit.S1).Children(func() {
			for _, col := range []ui.Color{kit.Vo, kit.Da, kit.Vi} {
				ui.Box(c).Size(22, 4).Radius(2).Background(col)
			}
		})
	})
}

// starterCard 是一张引导卡；lead 是第一张（整行宽、橙描边、右边「开始」：这一屏唯一的主操作）。
func (a *App) starterCard(c *ui.Context, i int, s plugin.Starter, lead bool) {
	w := float32(welcomeWidth-kit.S3) / 2
	if i == 0 {
		w = welcomeWidth
	}
	b := ui.ButtonBase(c).Key(fmt.Sprintf("starter-%d", i)).Label(s.Label).Justify(ui.Start).AlignItems(ui.Center).Gap(kit.S3).
		Width(w).Shrink(1).Padding(kit.S3, kit.S4).Radius(kit.R16).Background(kit.CardBg).Border(kit.Hair, kit.LineStr)
	switch {
	case lead:
		b = b.Border(1, kit.Brand)
	case b.Hovered():
		b = b.Border(1, kit.Brand).Background(kit.Surface2)
	}
	size := float32(40)
	if i == 0 {
		size = 56
	}
	if b.Children(func() {
		switch {
		case s.Art != "":
			kit.Thumb(c, s.Art, size, size, kit.R12)
		case s.Icon != nil:
			ui.Column(c).Size(size, size).Radius(kit.R12).Background(kit.BrandT).Center().Shrink(0).Children(func() {
				ui.Icon(c, s.Icon).FontSize(kit.IconL).TextColor(kit.BrandInk)
			})
		default:
			ui.Column(c).Size(size, size).Radius(kit.R12).Background(kit.BrandT).Shrink(0)
		}
		ui.Column(c).Gap(kit.S1).Grow(1).Shrink(1).Children(func() {
			ui.Row(c).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
				ui.Text(c, s.Label).FontSize(kit.FSmall).FontWeight(600).TextColor(kit.Ink).MaxLines(1).Ellipsis("…").Shrink(1)
				if s.Attr != "" { // 属性写字（「舞蹈」），不只靠颜色（11-30 critique P1-2）
					ui.Row(c).Gap(kit.S1).AlignItems(ui.Center).Shrink(0).Children(func() {
						ui.Box(c).Size(7, 7).Radius(4).Background(kit.AttrColor(s.Attr))
						ui.Text(c, labels.Attr(s.Attr)).FontSize(kit.FNote).TextColor(kit.Ink2)
					})
				}
			})
			if s.Sub != "" {
				ui.Text(c, s.Sub).FontSize(kit.FNote).TextColor(kit.Ink2).MaxLines(1).Ellipsis("…")
			}
		})
		if lead {
			kit.PrimaryLook(c, "开始")
		}
	}).Clicked() {
		switch {
		case s.Run != nil:
			s.Run(a)
		case strings.HasPrefix(s.Say, "/"):
			a.submit(s.Say)
		default:
			a.Send(s.Say)
		}
	}
}
