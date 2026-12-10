package start

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// upgradeCard 是宿主按 CLI 的 support_upgrade_ask（error.data）做出来的问卡（N278 PR 4，形状同 shell.AskCard）。
func upgradeCard(t *testing.T, ptTotal string) plugin.Card {
	t.Helper()
	raw := `{"type":"support_upgrade","status":"waiting","message":"发现了更好的支援卡，是否将支援卡升级？",` +
		`"items":[{"support_card_id":"s_card-3-0070","name":"光に向かって","rarity":"SSR","level_now":1,"level_target":60,"pt":207700},` +
		`{"support_card_id":"s_card-2-0001","name":null,"rarity":"SR","level_now":20,"level_target":40,"pt":` + map[bool]string{true: "2100", false: "null"}[ptTotal != "null"] + `}],` +
		`"pt_total":` + ptTotal + `,"pt_have":null,"args":["hajime","--idol","i_card-skin-ttmr-3-0012","--difficulty","pro"]}`
	var c plugin.Card
	if err := json.Unmarshal([]byte(raw), &c); err != nil {
		t.Fatal(err)
	}
	return c
}

func upgradeTester(t *testing.T, h *plugintest.Host, card plugin.Card) *ui.Tester {
	t.Helper()
	v := New().Cards["support_upgrade"]
	if v == nil {
		t.Fatal("开局插件没认领 support_upgrade 卡")
	}
	tt := ui.NewTester(func(c *ui.Context) { v(c, h, card) }, 760, 600)
	tt.Frame()
	tt.Frame() // 资料库名字在后台查（假宿主同步），第二帧就有
	return tt
}

// N278：问卡写用户的原话当标题，每张卡一行「名字 LvA → LvB · 约 N Pt」（查不到消耗写「Pt 未知」），合计一行，持有 Pt 开局前在游戏里读。
func TestSupportUpgradeCardRows(t *testing.T) {
	tt := upgradeTester(t, host(), upgradeCard(t, "null"))
	for _, s := range []string{
		"发现了更好的支援卡，是否将支援卡升级？",
		"光に向かって", "Lv1 → Lv60 · 约 207,700 Pt",
		"支援卡甲", "Lv20 → Lv40 · Pt 未知", // 名字没带：用资料库的中文名，不露编号
		"合计", "Pt 未知（1 张卡查不到消耗）",
		"持有 Pt", "开局前在游戏里读",
		"升级", "不升级", "取消",
	} {
		if !tt.HasText(s) {
			t.Errorf("问卡没有 %q：%q", s, tt.Texts())
		}
	}
	for _, s := range tt.Texts() {
		if strings.Contains(s, "s_card") || strings.Contains(s, "--") {
			t.Errorf("露出了编号 / 命令行：%q", s)
		}
	}
	tt2 := upgradeTester(t, host(), upgradeCard(t, "209800"))
	if !tt2.HasText("约 209,800 Pt") {
		t.Errorf("合计没写：%q", tt2.Texts())
	}
}

// 「升级」「不升级」按原来的开局参数加 --support-upgrade yes / no 重新发起开局（不经过 agent）；点过一次就不能再点。
func TestSupportUpgradeCardButtons(t *testing.T) {
	base := []string{"run", "start", "hajime", "--idol", "i_card-skin-ttmr-3-0012", "--difficulty", "pro"}
	for label, want := range map[string]string{"升级": "yes", "不升级": "no"} {
		h, card := host(), upgradeCard(t, "null")
		tt := upgradeTester(t, h, card)
		if err := plugintest.ClickButton(tt, label); err != nil {
			t.Fatal(err)
		}
		tt.Frame()
		if len(h.RunArgs_) != 1 {
			t.Fatalf("%s：发起了 %v", label, h.RunArgs_)
		}
		got := h.RunArgs_[0][1:]
		if strings.Join(got, " ") != strings.Join(append(append([]string{}, base...), "--support-upgrade", want), " ") {
			t.Errorf("%s：参数 %v", label, got)
		}
		if card["status"] != "picked" || card["picked"] != want {
			t.Errorf("%s：卡 %+v", label, card)
		}
		for _, l := range []string{"升级", "不升级", "取消"} {
			_ = plugintest.ClickButton(tt, l)
		}
		if len(h.RunArgs_) != 1 || card["status"] != "picked" {
			t.Errorf("%s：点过还能再点 %v %+v", label, h.RunArgs_, card)
		}
	}
}

// 「取消」只关掉这张卡（不当成「不升级」），不发起任何命令。
func TestSupportUpgradeCardCancel(t *testing.T) {
	h, card := host(), upgradeCard(t, "null")
	tt := upgradeTester(t, h, card)
	if err := plugintest.ClickButton(tt, "取消"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if len(h.RunArgs_) != 0 || card["status"] != "cancelled" {
		t.Errorf("取消：%v %+v", h.RunArgs_, card)
	}
}

// 助手还在回复时不能点（同选择卡）。
func TestSupportUpgradeCardWaitsWhileBusy(t *testing.T) {
	h, card := host(), upgradeCard(t, "null")
	h.Busy_ = true
	tt := upgradeTester(t, h, card)
	for _, l := range []string{"升级", "不升级", "取消"} {
		_ = plugintest.ClickButton(tt, l)
	}
	if len(h.RunArgs_) != 0 || card["status"] != "waiting" {
		t.Errorf("忙的时候不该能点：%v %+v", h.RunArgs_, card)
	}
	if !tt.HasText("请等待当前回复完成。") {
		t.Errorf("没写为什么点不了：%q", tt.Texts())
	}
}
