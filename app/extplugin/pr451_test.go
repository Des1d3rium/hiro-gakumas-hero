package extplugin

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// PR #451 CodeRabbit：插件 tab 的内置 id 不能和旧版允许的外部插件 id 重名。
func TestTabIDDoesNotShadowOldExternalIDs(t *testing.T) {
	if idRe.MatchString(TabID) {
		t.Fatalf("TabID %q 是合法的外部插件 id，会和以前装的同名插件冲突", TabID)
	}
	dir := t.TempDir()
	writeManifest(t, dir, map[string]any{"id": "plugins", "name": "旧插件", "command": []string{"x"}})
	if _, err := LoadManifest(dir); err != nil {
		t.Fatalf("以前装的 id=plugins 外部插件应照常能读：%v", err)
	}
}

// PR #451 CodeRabbit：权限、接管开关里的页面名走 labels.Page，不显示 HIF_EXAM 这类原名。
func TestPageNameUsesLabels(t *testing.T) {
	if got := pageName("HIF_EXAM"); got == "HIF_EXAM" || got == "" {
		t.Fatalf("HIF_EXAM 应显示中文名，得到 %q", got)
	}
	if got := pageName("NIA_AUDITION_SELECT"); got != "N.I.A 选试镜" {
		t.Fatalf("labels 没收的育成页用 pageLabel，得到 %q", got)
	}
}

// PR #451 CodeRabbit：插件目录被整个删掉（一个都没装了）时，Load 也要把 advisors.json 里的旧项清掉。
func TestLoadClearsAdvisorsWhenNothingInstalled(t *testing.T) {
	m, home := installAdvisor(t)
	if err := m.Approve("adv"); err != nil {
		t.Fatal(err)
	}
	if ps := readAdvisorsJSON(t, home); len(ps) != 1 {
		t.Fatalf("同意后应有 1 项：%v", ps)
	}
	if err := os.RemoveAll(filepath.Join(home, "plugins", "adv")); err != nil {
		t.Fatal(err)
	}
	m.Load()
	if ps := readAdvisorsJSON(t, home); len(ps) != 0 {
		t.Fatalf("插件目录没了，advisors.json 还留着：%v", ps)
	}
}

// PR #451 CodeRabbit：服务器屏蔽名单里原因写空，也要算屏蔽（原来空原因被当成没屏蔽）。
func TestBlockedWithEmptyReasonStillBlocks(t *testing.T) {
	m := &Manager{Home: t.TempDir()}
	m.market.Blocked = append(m.market.Blocked, struct {
		ID     string `json:"id"`
		Reason string `json:"reason"`
	}{ID: "bad", Reason: ""})
	if why := m.marketBlockedLocked("bad"); why == "" {
		t.Fatal("原因为空也要算屏蔽")
	}
	if st := m.Market(); st.Blocked["bad"] == "" {
		t.Fatal("界面看到的屏蔽原因不能为空")
	}
	if why := m.marketBlockedLocked("ok"); why != "" {
		t.Fatalf("没在名单里的不算屏蔽：%q", why)
	}
}

// PR #451 CodeRabbit：strategy.json 的接管归属要按 hiro 的查找顺序（模式键优先，没写回退全局），
// 关掉时全局也写着它就明确写 builtin；别的键里的大整数原样保留。
func TestStrategyOwnerFallbackAndTurnOff(t *testing.T) {
	m, home := installAdvisor(t)
	if err := m.Approve("adv"); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(home, "strategy.json")
	raw := `{"version":1,"exam":"adv","produce":{"CONSULT":"adv"},"options":{"x":{"seed":12345678901234567890}}}`
	if err := os.WriteFile(path, []byte(raw), 0o644); err != nil {
		t.Fatal(err)
	}
	d, _, err := m.readStrategy()
	if err != nil {
		t.Fatal(err)
	}
	hif := DecisionPoint{"exam_advisor", "hif", ""}
	if got := ownerIn(d, hif); got != "adv" {
		t.Fatalf("全局 exam 写着 adv，H.I.F 实际归 adv，得到 %q", got)
	}
	if got := otherOwner(d, hif, "other"); got != "adv" {
		t.Fatalf("打开别的插件前要看到全局回退的 adv，得到 %q", got)
	}
	if err := m.SetDecisionPoint("adv", "exam_advisor", "hif", "", false); err != nil {
		t.Fatal(err)
	}
	if err := m.SetDecisionPoint("adv", "produce_advisor", "hif", "CONSULT", false); err != nil {
		t.Fatal(err)
	}
	b, _ := os.ReadFile(path)
	var got map[string]any
	if err := json.Unmarshal(b, &got); err != nil {
		t.Fatal(err)
	}
	if got["exam.hif"] != "builtin" || got["exam"] != "adv" {
		t.Fatalf("关掉 H.I.F 要写 exam.hif=builtin、全局不动：%s", b)
	}
	if pm, _ := got["produce.hif"].(map[string]any); pm["CONSULT"] != "builtin" {
		t.Fatalf("关掉 H.I.F 相談要写 builtin：%s", b)
	}
	if !strings.Contains(string(b), "12345678901234567890") {
		t.Fatalf("大整数要原样写回：%s", b)
	}
	d2 := map[string]any{"produce.hif": map[string]any{"ACTION_SELECT": "a", "CONSULT": "b"}}
	if got := ownerIn(d2, DecisionPoint{"produce_advisor", "hif", ""}); got != "" {
		t.Fatalf("不同页面归不同插件时整模式不算归谁，得到 %q", got)
	}
}
