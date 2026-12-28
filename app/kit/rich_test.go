package kit

import "testing"

func TestRichSpans(t *testing.T) {
	got := richSpans("推荐 **大薯ki** +++22%++ --−11%-- * ~~暂无数据~~", Ink2)
	want := []struct {
		text string
		bold bool
	}{{"推荐 ", false}, {"大薯ki", true}, {" ", false}, {"+22%", true}, {" ", false}, {"−11%", false}, {" * ", false}, {"暂无数据", false}}
	if len(got) != len(want) {
		t.Fatalf("%+v", got)
	}
	for i, w := range want {
		if got[i].Text != w.text || (got[i].Weight == 600) != w.bold {
			t.Errorf("%d：%+v，要 %+v", i, got[i], w)
		}
	}
	if got[3].Color != GoodInk || got[5].Color != BadInk || got[7].Color != Ink3 {
		t.Errorf("绿 / 红 / 浅色不对：%+v", got)
	}
}
