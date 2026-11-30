package kit

import (
	"bytes"
	"io/fs"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"

	"github.com/egoist/mygo/ui"
)

func lum(c ui.Color) float64 {
	f := func(v uint8) float64 {
		x := float64(v) / 255
		if x <= 0.03928 {
			return x / 12.92
		}
		return math.Pow((x+0.055)/1.055, 2.4)
	}
	return 0.2126*f(c.R) + 0.7152*f(c.G) + 0.0722*f(c.B)
}

func contrast(a, b ui.Color) float64 {
	la, lb := lum(a), lum(b)
	if la < lb {
		la, lb = lb, la
	}
	return (la + 0.05) / (lb + 0.05)
}

// 11-30 界面美化：写字用的颜色在每种浅底上都要过 WCAG AA（4.5:1）。改色板时这里会红。
func TestTextColorsMeetAA(t *testing.T) {
	inks := map[string]ui.Color{"Ink": Ink, "Ink2": Ink2, "Ink3": Ink3, "BrandInk": BrandInk, "WarnInk": WarnInk, "GoodInk": GoodInk, "BadInk": BadInk, "BlueInk": BlueInk}
	bgs := map[string]ui.Color{"Bg": Bg, "CardBg": CardBg, "Side": Side, "Surface2": Surface2, "BrandT": BrandT, "WarnT": WarnT, "BadT": BadT,
		"GoodT（叠在卡片白底上）": GoodT.Over(CardBg), "BlueT（叠在卡片白底上）": BlueT.Over(CardBg)}
	// 主按钮白字（11-30 用户定加深主按钮色）
	if r := contrast(OnPrim, Primary_); r < 4.5 {
		t.Errorf("主按钮白字 %.2f:1，不到 4.5", r)
	}
	for in, ic := range inks {
		for bn, bc := range bgs {
			if r := contrast(ic, bc); r < 4.5 {
				t.Errorf("%s 在 %s 上 %.2f:1，不到 4.5", in, bn, r)
			}
		}
	}
	// 层级：Ink2、Ink3 要分得开
	if r := contrast(Ink2, Ink3); r < 1.4 {
		t.Errorf("Ink2 / Ink3 太接近：%.2f", r)
	}
}

// 亮色当字时自动换深色；色点仍用亮色。
func TestInkOf(t *testing.T) {
	for _, c := range []struct{ in, want ui.Color }{{Brand, BrandInk}, {Good, GoodInk}, {Bad, BadInk}, {Blue, BlueInk}, {Ink2, Ink2}} {
		if InkOf(c.in) != c.want {
			t.Errorf("InkOf(%v) = %v，要 %v", c.in, InkOf(c.in), c.want)
		}
	}
}

func TestEmptyStateAndCalloutNextSteps(t *testing.T) {
	got := ""
	tt := ui.NewTester(func(c *ui.Context) {
		ui.Column(c).Children(func() {
			EmptyState(c, "es", "还没有编成方案", "先在上面选一张偶像卡", Act{Label: "生成方案", Do: func() { got = "gen" }})
			Callout(c, "co", CalloutBad, "没读到用量", "用量记录读不出来：文件被占用", false, Act{Label: "再读一次", Do: func() { got = "retry" }})
		})
	}, 600, 400)
	tt.Frame()
	for _, s := range []string{"还没有编成方案", "先在上面选一张偶像卡", "没读到用量", "用量记录读不出来：文件被占用"} {
		if !tt.HasText(s) {
			t.Errorf("没有 %q：%q", s, tt.Texts())
		}
	}
	if err := tt.Click("生成方案"); err != nil {
		t.Fatal(err)
	}
	if got != "gen" {
		t.Errorf("空状态的下一步：%q", got)
	}
	if err := tt.Click("再读一次"); err != nil {
		t.Fatal(err)
	}
	if got != "retry" {
		t.Errorf("出错的下一步：%q", got)
	}
}

// 折叠时标题后面写摘要，点开显示内容、摘要不再重复。
func TestDisclosureSummary(t *testing.T) {
	open := false
	tt := ui.NewTester(func(c *ui.Context) {
		Disclosure(c, "ds", "考试出牌", "全部搜索", &open, func() { ui.Text(c, "里面的选项") })
	}, 600, 300)
	tt.Frame()
	if !tt.HasText("考试出牌 · 全部搜索") || tt.HasText("里面的选项") {
		t.Fatalf("收起：%q", tt.Texts())
	}
	if err := tt.Click("考试出牌 · 全部搜索"); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 30; i++ {
		tt.Frame()
	}
	if !open || !tt.HasText("里面的选项") {
		t.Errorf("点开：%v %q", open, tt.Texts())
	}
}

// 灰掉的主按钮点不了，字照样读得清（不靠半透明）。
func TestPrimaryOff(t *testing.T) {
	n := 0
	tt := ui.NewTester(func(c *ui.Context) {
		ui.Column(c).Children(func() {
			if PrimaryOff(c, "开始", true).Clicked() {
				n++
			}
			Loading(c, "正在读最近几局…")
		})
	}, 400, 200)
	tt.Frame()
	_ = tt.Click("开始")
	if n != 0 {
		t.Error("灰掉的不能点")
	}
	if !tt.HasText("正在读最近几局…") {
		t.Errorf("加载中：%q", tt.Texts())
	}
	if r := contrast(Ink2, Surface2); r < 4.5 {
		t.Errorf("灰按钮字 %.2f", r)
	}
}

// 防回潮（#264 审查）：kit 之外不直接拿亮色当字色（亮色只做色点、描边；写字用 *Ink 或 kit.InkOf）。
func TestNoBrightTextColorOutsideKit(t *testing.T) {
	bright := regexp.MustCompile(`TextColor\(kit\.(Good|Bad|Brand|Blue|Warn|Vo|Da|Vi)\)`)
	err := filepath.WalkDir("..", func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() && (d.Name() == "kit" || d.Name() == "build" || strings.HasPrefix(d.Name(), ".")) && path != ".." {
			return filepath.SkipDir
		}
		if d.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
			return nil
		}
		b, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		for i, line := range strings.Split(string(b), "\n") {
			if bright.MatchString(line) {
				t.Errorf("%s:%d 拿亮色当字色：%s", path, i+1, strings.TrimSpace(line))
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

// 「减少动态效果」时 Loading 不转圈（#264 审查）：连画两帧，开了的两帧一样，没开的会动。
func TestLoadingReduceMotion(t *testing.T) {
	frames := func(reduce bool) (a, b []byte) {
		tt := ui.NewTesterWith(func(c *ui.Context) { Loading(c, "正在读…") }, 300, 80, ui.TesterOptions{Preferences: ui.Preferences{ReduceMotion: reduce}})
		tt.Frame()
		a = append([]byte{}, tt.Image().Pix...)
		tt.Advance(300 * time.Millisecond)
		tt.Frame()
		return a, tt.Image().Pix
	}
	if a, b := frames(true); !bytes.Equal(a, b) {
		t.Error("减少动态效果时不该动")
	}
	if a, b := frames(false); bytes.Equal(a, b) {
		t.Error("没开时应该在转（这条用来确认上面的比较有效）")
	}
}
