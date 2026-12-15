package shell

import (
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// N69（rc12/shots/09、b4/）：复盘 / 插件网页面板写的是 WebView.Grow(1).MinHeight(480)，可页面模式和对话右侧面板都把面板
// 放在滚动容器里，滚动容器里的高度没有上限，Grow(1) 撑不开，网页一直只有 480 高、内容被截在上半截。
// 插件用 FullHeight 说明哪些子页自己占满高度（整页网页）：这两处容器对这种子页不套滚动，Grow(1) 才撑得开；别的子页照旧滚动。
func fillReg(h *ui.Handle, ctx **ui.Context) *plugin.Registry {
	reg := viewReg()
	reg.Add(&plugin.Plugin{ID: "web", Name: "网页",
		Panel: func(c *ui.Context, _ plugin.Host, route string) {
			*ctx = c
			ui.Box(c).Grow(1).MinHeight(480).Bind(h) // 同 webpanel.go 里的 WebView
		},
		FullHeight: func(route string) bool { return route == "page" }})
	return reg
}

func TestFullHeightRouteFillsPage(t *testing.T) {
	var h ui.Handle
	var ctx *ui.Context
	a, _ := newPagesApp(&fakeCall{}, fillReg(&h, &ctx))
	tt := ui.NewTester(a.View, 1280, 900)
	a.OpenPanel("web", "page")
	tt.Frame()
	tt.Frame()
	if got := h.Bounds(ctx).H; got < 700 {
		t.Errorf("页面模式整页网页只有 %.0f 高（窗口 900），没撑满", got)
	}
	a.OpenPanel("web", "list") // 不是整页网页的子页：照旧在滚动容器里
	tt.Frame()
	tt.Frame()
	if got := h.Bounds(ctx).H; got != 480 {
		t.Errorf("普通子页 %.0f 高，应照旧按内容（480）", got)
	}
}

func TestFullHeightRouteFillsSidePanel(t *testing.T) {
	var h ui.Handle
	var ctx *ui.Context
	a, _ := newPagesApp(&fakeCall{}, fillReg(&h, &ctx))
	a.SetMode(ModeChat)
	tt := ui.NewTester(a.View, 1280, 900)
	a.OpenPanel("web", "page")
	tt.Frame()
	tt.Frame()
	if !a.ui.panelOpen {
		t.Fatal("对话界面没打开右侧面板")
	}
	if got := h.Bounds(ctx).H; got < 700 {
		t.Errorf("右侧面板整页网页只有 %.0f 高（窗口 900），没撑满", got)
	}
}
