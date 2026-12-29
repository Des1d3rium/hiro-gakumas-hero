package kit

import (
	"regexp"

	"github.com/egoist/mygo/ui"
)

// 一行文字里的强调（只给界面自己写的文案用，不要拿来画外部内容）：
// **加粗**、++更好（绿）++、--更差（红）--、~~没有数据（浅色）~~。
var richMark = regexp.MustCompile(`\*\*(.+?)\*\*|\+\+(.+?)\+\+|--(.+?)--|~~(.+?)~~`)

// strong 是加粗字的颜色，零值 = 跟这段文字一样。
func richSpans(s string, strong ui.Color) []ui.Span {
	styles := []ui.Span{{Weight: 600, Color: strong}, {Weight: 600, Color: GoodInk}, {Color: BadInk}, {Color: Ink3}}
	var out []ui.Span
	at := 0
	for _, m := range richMark.FindAllStringSubmatchIndex(s, -1) {
		if m[0] > at {
			out = append(out, ui.Span{Text: s[at:m[0]]})
		}
		for i, st := range styles {
			if from := m[2+2*i]; from >= 0 {
				st.Text = s[from:m[3+2*i]]
				out = append(out, st)
			}
		}
		at = m[1]
	}
	if at < len(s) {
		out = append(out, ui.Span{Text: s[at:]})
	}
	return out
}

// Rich 画带强调的一段文字；没有标记时就是普通文字。
func Rich(c *ui.Context, s string) ui.Element { return rich(c, s, ui.Color{}) }

func rich(c *ui.Context, s string, strong ui.Color) ui.Element {
	if !richMark.MatchString(s) {
		return ui.Text(c, s)
	}
	return ui.RichText(c, richSpans(s, strong)...)
}

// RichNote 同 Note，可以带强调；加粗的字比说明文字深一档。
func RichNote(c *ui.Context, s string) ui.Element {
	return rich(c, s, Ink2).FontSize(FNote).TextColor(Ink3).Wrap()
}
