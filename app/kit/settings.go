package kit

import "github.com/egoist/mygo/ui"

// 设置页的一组设置（12-27）：小标题 + 白底细线框，里面每行左边写标题和说明、右边是控件；窗口窄时控件换到下一行。

// SettingBox 画小标题和框；body 里放 SettingRow / SettingSwitch。返回标题（跳转时滚到它）。
func SettingBox(c *ui.Context, key, title string, body func()) ui.Element {
	var head ui.Element
	ui.Column(c).Key(key).Gap(S3).Padding(S2, 0, 0, 0).Children(func() {
		head = ui.Text(c, title).FontSize(FLead).FontWeight(650).TextColor(Ink).Wrap()
		SettingFrame(c).Children(body)
	})
	return head
}

// SettingFrame 是一组设置的白底细线框（不带标题）。
func SettingFrame(c *ui.Context) ui.Element {
	return ui.Column(c).Radius(R12).Border(Hair, Line).Background(CardBg).Clip().Dividers(Hair, Line)
}

// SettingRow 是一行：标题、说明（可空，可带 rich.go 的强调）、右边的控件。control 返回控件时用标题给它命名（读屏；点标题也等于点它）。
func SettingRow(c *ui.Context, key, title, note string, control func() ui.Element, tags ...string) {
	ui.Row(c).Key(key).Gap(S4).AlignItems(ui.Center).Wrap().Padding(10, S4).Children(func() {
		var name ui.Element
		ui.Column(c).Gap(S0).Grow(1).Shrink(1).Basis(220).Children(func() {
			ui.Row(c).Gap(S3).AlignItems(ui.Center).Wrap().Children(func() {
				name = ui.Text(c, title).FontSize(FBody).TextColor(Ink).Wrap()
				for _, t := range tags {
					Tag(c, t, BlueInk, BlueT)
				}
			})
			if note != "" {
				RichNote(c, note)
			}
		})
		if control != nil {
			if e := control(); e.Valid() {
				e.LabelledBy(name)
			}
		}
	})
}

// SettingSwitch 是一行开关；off 时灰掉点不动。这一帧改了返回 true。
func SettingSwitch(c *ui.Context, key, title, note string, on *bool, off bool, tags ...string) bool {
	before := *on
	SettingRow(c, key, title, note, func() ui.Element { return ui.Switch(c, on).Disabled(off).Shrink(0) }, tags...)
	return *on != before
}

// Choice 是下拉选一项：i 是 options 里的序号。
func Choice(c *ui.Context, i *int, options []string) ui.Element {
	sel := options[min(max(*i, 0), len(options)-1)]
	e := ui.Select(c, &sel, options).Shrink(0)
	for j, o := range options {
		if o == sel {
			*i = j
		}
	}
	return e
}

// TableRow 是表格的一行（算法对比）：按 widths 的比例分列；head 是表头。格子里可带 rich.go 的强调。
func TableRow(c *ui.Context, key string, widths []float32, cells []string, head bool) {
	ui.Row(c).Key(key).Gap(S4).AlignItems(ui.Start).Padding(S3, S4).Children(func() {
		for i, t := range cells {
			e := Rich(c, t).FontSize(FSmall).TextColor(Ink).Wrap().Grow(widths[i]).Shrink(1).Basis(0)
			switch {
			case head:
				e.FontSize(FNote).FontWeight(600).TextColor(Ink3)
			case i == 0:
				e.FontWeight(600)
			}
		}
	})
}
