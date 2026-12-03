package plan

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

const planJSON = `{"created":"2026-11-23 20:00","idol":{"id":"i_card-skin-ttmr-3-0012","name":"月村手毬"},"main_attr":"Vo",
 "support":{"set":2,"own":[{"id":"s_card-2-0001","name":"一緒に行こう！","attr":"Vo","level":50,"why":["Vo 主力"]}],"rental":{"id":"s_card-3-0070","name":"光に向かって","attr":"Vo"}},
 "memory":{"set":1,"chosen":[{"card_id":"p_card-1","name":"アイドル宣言","upgrade":1,"timing":"start"}]},"notes":["主属性按初定 Vo"]}`

func host() *plugintest.Host {
	return plugintest.New(map[string]string{
		"plan show":      planJSON,
		"catalog lookup": `{"items":{"s_card-2-0001":{"name":"一起去吧！"}}}`,
		"catalog sprite": `{"path":""}`,
	})
}

func TestFormationCardShowsSupportsAndMemories(t *testing.T) {
	h, p := host(), New()
	var card map[string]any
	_ = decode(planJSON, &card)
	v := p.Cards["formation"]
	tt := ui.NewTester(func(c *ui.Context) {
		ui.Column(c).Fill().Children(func() { v(c, h, plugin.Card{"type": "formation", "plan": card}) })
	}, 760, 600)
	for _, s := range []string{"开局编成方案", "月村手毬", "一起去吧！", "租借", "アイドル宣言", "开局"} {
		if !tt.HasText(s) {
			t.Errorf("编成卡没有 %q：%q", s, tt.Texts())
		}
	}
}

func TestWriteFormationAsksConfirm(t *testing.T) {
	h, p := host(), New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 520, 1600)
	if err := plugintest.ClickButton(tt, "写入游戏"); err != nil {
		t.Fatalf("%v %q", err, tt.Texts())
	}
	if len(h.RunArgs_) != 1 || strings.Join(h.RunArgs_[0][1:], " ") != "run start write-formation --scenario hajime" {
		t.Errorf("写编成：%v", h.RunArgs_)
	}
}

func TestContextSummarizesPlan(t *testing.T) {
	h, p := host(), New()
	out := p.Context(context.Background(), h)
	for _, s := range []string{"月村手毬", "主属性 声乐", "支援卡编成 2", "回忆编成 1", "11-23"} {
		if !strings.Contains(out, s) {
			t.Errorf("上下文没有 %q：\n%s", s, out)
		}
	}
}

// CR#11：对话里出了新的编成卡后，面板要重新读，不能还显示旧方案。
func TestPanelReloadsAfterNewFormationCard(t *testing.T) {
	h, p := host(), New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 520, 1600)
	h.Resp["plan show"] = okRes(strings.Replace(planJSON, "2026-11-23 20:00", "2026-11-24 09:00", 1))
	var card map[string]any
	_ = decode(strings.Replace(planJSON, "2026-11-23 20:00", "2026-11-24 09:00", 1), &card)
	cv := ui.NewTester(func(c *ui.Context) {
		ui.Column(c).Children(func() { p.Cards["formation"](c, h, plugin.Card{"type": "formation", "plan": card}) })
	}, 600, 600)
	_ = cv
	tt.Frame()
	if !tt.HasText("生成时间 2026-11-24 09:00") {
		t.Errorf("面板没换成新方案：%q", tt.Texts())
	}
}

func okRes(s string) hiroapi.Result { return hiroapi.Result{OK: true, Data: []byte(s)} }

// CR2#4：对话里旧的编成卡一直在画，也不能把面板里新的方案清掉。
func TestOldFormationCardDoesNotClearNewerPlan(t *testing.T) {
	h, p := host(), New()
	newer := strings.Replace(planJSON, "2026-11-23 20:00", "2026-11-24 09:00", 1)
	h.Resp["plan show"] = okRes(newer)
	var old map[string]any
	_ = decode(planJSON, &old)
	n := 0
	tt := ui.NewTester(func(c *ui.Context) {
		ui.Column(c).Fill().Children(func() {
			p.Cards["formation"](c, h, plugin.Card{"type": "formation", "plan": old})
			p.Panel(c, h, "")
		})
	}, 600, 1400)
	for i := 0; i < 3; i++ {
		tt.Frame()
	}
	for _, c := range h.Calls {
		if strings.Join(c, " ") == "plan show" {
			n++
		}
	}
	if n > 1 || !tt.HasText("生成时间 2026-11-24 09:00") {
		t.Errorf("plan show 读了 %d 次，面板：%v", n, tt.HasText("生成时间 2026-11-24 09:00"))
	}
}

// 11-26：方案没定编成号时，对话里的方案卡要写明（原来卡上什么都不提，开局确认后才报「new 开局要编成号」）；方案备注也要显示
func TestCardWarnsWhenSetMissingAndShowsNotes(t *testing.T) {
	h, p := host(), New()
	noSet := strings.Replace(strings.Replace(planJSON, `"set":2`, `"set":null`, 1), `"set":1`, `"set":null`, 1)
	noSet = strings.Replace(noSet, `"notes":["主属性按初定 Vo"]`, `"notes":["支援卡技能数据缺失，建议手动挑"]`, 1)
	var card map[string]any
	_ = decode(noSet, &card)
	v := p.Cards["formation"]
	tt := ui.NewTester(func(c *ui.Context) {
		ui.Column(c).Fill().Children(func() { v(c, h, plugin.Card{"type": "formation", "plan": card}) })
	}, 760, 800)
	all := strings.Join(tt.Texts(), "\n")
	for _, s := range []string{"未指定编成位", "建议手动挑"} {
		if !strings.Contains(all, s) {
			t.Errorf("方案卡没有 %q：%q", s, tt.Texts())
		}
	}
}

// CodeRabbit #88：编成页「重新生成」要能填编成号（不打字的玩家也能补上），读过编成位时列出空着的号一点就填
func TestRegeneratePlanWithSetNumbers(t *testing.T) {
	h := plugintest.New(map[string]string{
		"plan show":       strings.Replace(strings.Replace(planJSON, `"set":2`, `"set":null`, 1), `"set":1`, `"set":null`, 1),
		"catalog lookup":  `{"items":{}}`,
		"catalog sprite":  `{"path":""}`,
		"info formations": `{"kind":"formations","scanned_at":"2026-11-26 01:00:00","items":[{"mode":"hajime","kind":"support","set":3,"filled":0},{"mode":"hajime","kind":"support","set":4,"filled":5},{"mode":"hajime","kind":"memory","set":7,"filled":0}]}`,
		"plan formation":  `{"ok":true}`,
	})
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 520, 1600)
	tt.Frame()
	tt.Frame()
	// 有方案时编成号在收起的「生成设置」里（11-30 界面美化）：先展开
	if err := tt.Click("生成设置 · 主属性自动 · SP 至少 2 / 1"); err != nil {
		t.Fatalf("%v %q", err, tt.Texts())
	}
	for i := 0; i < 30; i++ {
		tt.Frame()
	}
	for _, l := range []string{"用支援卡编成 3", "用回忆编成 7"} {
		if err := plugintest.ClickButton(tt, l); err != nil {
			t.Fatalf("%v %q", err, tt.Texts())
		}
	}
	if tt.HasText("用支援卡编成 4") {
		t.Error("有东西的编成位不该列成空的")
	}
	if err := plugintest.ClickButton(tt, "重新生成"); err != nil {
		t.Fatal(err)
	}
	var got string
	for _, c := range h.Calls {
		if strings.HasPrefix(strings.Join(c, " "), "plan formation") {
			got = strings.Join(c, " ")
		}
	}
	if !strings.Contains(got, "--support-set 3") || !strings.Contains(got, "--memory-set 7") {
		t.Errorf("重新生成没带编成号：%q", got)
	}
}

// 11-26 真窗口：对话里的编成方案卡还是「租借：名字」一行一张、回忆没图标。和确认卡一样：小块、tag 在行尾、回忆按 card_id 取图。
func TestFormationCardUsesTilesTagAtEndMemoryIcon(t *testing.T) {
	common.Shared.Reset() // 别的测试查过同一批编号（当时资料库里没有）
	t.Cleanup(common.Shared.Reset)
	h := plugintest.New(map[string]string{
		"plan show":      planJSON,
		"catalog lookup": `{"items":{"s_card-2-0001":{"name":"一起去吧！"},"s_card-3-0070":{"name":"向着光"},"p_card-1":{"name":"偶像宣言","asset":"card-p_card-1"}}}`,
		"catalog sprite": `{"path":"/tmp/x.webp"}`,
	})
	p := New()
	var card map[string]any
	_ = decode(planJSON, &card)
	v := p.Cards["formation"]
	tt := ui.NewTester(func(c *ui.Context) {
		ui.Column(c).Width(620).Children(func() { v(c, h, plugin.Card{"type": "formation", "plan": card}) })
	}, 760, 700)
	tt.Frame()
	tt.Frame()
	name, ok1 := tt.Find("向着光")
	tag, ok2 := tt.Find("租借")
	if !ok1 || !ok2 || tag.X <= name.X {
		t.Errorf("租借要是行尾的 tag：名字 %v tag %v %q", name, tag, tt.Texts())
	}
	if tt.HasText("租借：向着光") {
		t.Error("不要再写成「租借：名字」")
	}
	mem, ok := tt.Find("偶像宣言+")
	timing, ok3 := tt.Find("开局")
	if !ok || !ok3 || timing.X <= mem.X {
		t.Errorf("回忆用中文名、时机 tag 在行尾：%v %v %q", mem, timing, tt.Texts())
	}
}

// 11-27 用户：按排行榜推荐率选 + SP 卡数量。编成页显示推荐率、SP 标签、为补 SP 换上的卡、SP 卡数和缺的卡。
const rateJSON = `{"created":"2026-11-27 20:00","idol":{"id":"i_card-skin-ttmr-3-0012","name":"月村手毬"},"main_attr":"Vo",
 "support":{"set":2,"method":"rate","share_source":"排行榜前 100（这张偶像卡）","sub_attr":"Da","sp_cards":{"Vo":2,"Da":1,"Vi":0},"sp_need":{"Vo":2,"Da":1},
  "own":[{"id":"s_card-2-0001","name":"一緒に行こう！","attr":"Vo","level":50,"share":0.93,"sp_attrs":[]},
         {"id":"s_card-3-0070","name":"光に向かって","attr":"Vo","level":40,"level_now":1,"share":null,"sp_attrs":["Vo","Da","Vi"],"swapped_in":true}],
  "missing":[{"id":"s_card-3-0079","name":"やっと見つけたぞ！","attr":"Da","share":0.92,"sp_attrs":["Da"],"have":null,"full":60,"instead":"おいしい顔","instead_id":"s_card-3-0005"}]},
 "memory":{"set":1,"chosen":[]},"notes":[]}`

func TestRatePlanShowsShareSPAndMissing(t *testing.T) {
	h := plugintest.New(map[string]string{"plan show": rateJSON, "catalog lookup": `{"items":{"s_card-3-0005":{"name":"好吃的表情"}}}`,
		"catalog sprite": `{"path":""}`})
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 900, 1600)
	tt.Frame()
	tt.Frame()
	has := func(sub string) bool {
		for _, x := range tt.Texts() {
			if strings.Contains(x, sub) {
				return true
			}
		}
		return false
	}
	for _, s := range []string{"推荐率 93%", "排行榜里没有", "Lv1，能升到 40", "全属性 SP", "为补 SP 换上", "声乐 SP 卡 2 / 2", "舞蹈 SP 卡 1 / 1", "缺的卡", "推荐率 92%", "舞蹈 SP", "没有", "现在顶替它的：好吃的表情"} { // 顶替卡显示中文名（CodeRabbit #214）
		if !has(s) {
			t.Errorf("编成页没有 %q：%q", s, tt.Texts())
		}
	}
}

// 12-01 用户：回忆也按排行榜使用率排、告诉玩家还差哪些回忆（同支援卡的「缺的卡」）。
const memRateJSON = `{"created":"2026-12-01 20:00","idol":{"id":"i_card-kcna-3-019","name":"倉本千奈"},"main_attr":"Vi",
 "support":{"set":2,"own":[]},
 "memory":{"set":4,"method":"rate","share_source":"排行榜前 100（这张偶像卡）","unsure":20,"scan_incomplete":false,
  "chosen":[{"card_id":"p_card-03-act-1_042","name":"積み重ね","upgrade":1,"timing":"start","share":0.87,"share_eff":0.87,"ranked":true,"why":[]},
            {"card_id":"p_card-03-act-1_050","name":"仕切り直し","upgrade":0,"timing":"start","share":0.65,"share_eff":0.4685,"ranked":true,"why":[]},
            {"card_id":"p_card-03-men-1_009","name":"補位","upgrade":1,"timing":"start","share":0.004,"share_eff":0.004,"ranked":false,"why":[]},
            {"card_id":"p_card-03-act-2_082","name":"トレンドリーダー","upgrade":1,"timing":"mid","share":null,"why":[]}],
  "missing":[{"card_id":"p_card-03-act-3_189","name":"羽ばたけ！","share":0.95,"have":null,"why":["库存没有这张卡的回忆"],
              "in_plan":false,"fills_empty":false,"instead":"トレンドリーダー","instead_id":"p_card-03-act-2_082"},
             {"card_id":"p_card-03-act-1_050","name":"仕切り直し","share":0.65,"have":{"count":1,"upgrade":0,"timing":"mid"},
              "why":["你的没强化（前排 93% 带强化过的）","你的是中间试验后才入手（开局牌组里没有）"],"in_plan":true},
             {"card_id":"p_card-03-men-3_060","name":"本領発揮","share":0.25,"have":null,"why":["库存没有这张卡的回忆"],
              "in_plan":false,"alone_instead":"トレンドリーダー","alone_instead_id":"p_card-03-act-2_082"},
             {"card_id":"p_card-03-men-1_001","name":"低い","share":0.06,"have":null,"why":["库存没有这张卡的回忆"],"in_plan":false},
             {"card_id":"p_card-03-men-1_002","name":"空き","share":0.5,"have":null,"why":["库存没有这张卡的回忆"],"in_plan":false,"fills_empty":true}]},
 "notes":[]}`

func TestMemoryRatePlanShowsShareAndMissing(t *testing.T) {
	common.Shared.Reset() // 卡名缓存是全局的：别的测试查过同一编号会拿到那边的中文名
	h := plugintest.New(map[string]string{"plan show": memRateJSON,
		"catalog lookup": `{"items":{"p_card-03-act-2_082":{"name":"潮流引领者"},"p_card-03-act-3_189":{"name":"展翅吧！"}}}`,
		"catalog sprite": `{"path":""}`})
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 900, 1600)
	tt.Frame()
	tt.Frame()
	has := func(sub string) bool {
		for _, x := range tt.Texts() {
			if strings.Contains(x, sub) {
				return true
			}
		}
		return false
	}
	for _, s := range []string{"使用率 87%", "排行榜里没有", "使用率 65%（没强化，按 47% 算）", "使用率 0.4%（太低，按流派表补位）", "使用率来自排行榜前 100（这张偶像卡）", "缺的回忆", "展翅吧！", "使用率 95%",
		"现在顶替它的：潮流引领者", "你的没强化（前排 93% 带强化过的）", "已在方案里，换成更好的一份", "只拿到它时顶替：潮流引领者",
		"拿到也排不进", "拿到就放进空位", "20 条扫描可疑"} {
		if !has(s) {
			t.Errorf("编成页没有 %q：%q", s, tt.Texts())
		}
	}
}

// 缺的回忆全是「有、但不够好」时，库存可疑 / 没扫完不用提醒（提醒只针对标「没有」的卡）。
func TestMemDoubtOnlyForMissingInInventory(t *testing.T) {
	var p Summary
	p.Memory.Unsure, p.Memory.ScanIncomplete = 3, true
	p.Memory.Missing = []memMiss{{ID: "a", Have: &struct {
		Count int `json:"count"`
	}{Count: 1}}}
	if d := memDoubt(&p); d != "" {
		t.Errorf("都有的时候不该提醒：%q", d)
	}
	p.Memory.Missing = append(p.Memory.Missing, memMiss{ID: "b"})
	if d := memDoubt(&p); !strings.Contains(d, "重扫回忆库存") || !strings.Contains(d, "3 条") {
		t.Errorf("有标「没有」的卡时要提醒两条原因：%q", d)
	}
}

// 旧的按估值方案（没有 method）：回忆行不写使用率，也没有「缺的回忆」。
func TestValueMemoryPlanHasNoShare(t *testing.T) {
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, host(), "") }), 900, 1600)
	tt.Frame()
	tt.Frame()
	if !tt.HasText("回忆") {
		t.Fatalf("编成页没画出来：%q", tt.Texts())
	}
	for _, x := range tt.Texts() {
		if strings.Contains(x, "使用率") || strings.Contains(x, "排行榜里没有") || strings.Contains(x, "缺的回忆") {
			t.Errorf("按估值的方案不该有 %q", x)
		}
	}
}

// 一张能用的回忆都没有（方案出错）时，缺的回忆照样列：这时最需要知道缺什么。
func TestMemoryMissingShownWithoutPlan(t *testing.T) {
	common.Shared.Reset() // 卡名缓存是全局的：别的测试查过同一编号会拿到那边的中文名
	js := `{"idol":{"id":"i_card-kcna-3-019"},"support":{"own":[]},"memory":{"error":"库存里没有能用的回忆","method":"rate","chosen":[],
	 "missing":[{"card_id":"p_card-03-act-3_189","name":"羽ばたけ！","share":0.95,"have":null,"why":["库存没有这张卡的回忆"],"fills_empty":true}],
	 "scan_incomplete":true},"notes":[]}`
	h := plugintest.New(map[string]string{"plan show": js, "catalog lookup": `{"items":{}}`, "catalog sprite": `{"path":""}`})
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 900, 1600)
	tt.Frame()
	tt.Frame()
	for _, s := range []string{"库存里没有能用的回忆", "缺的回忆", "羽ばたけ！", "重扫回忆库存"} {
		found := false
		for _, x := range tt.Texts() {
			found = found || strings.Contains(x, s)
		}
		if !found {
			t.Errorf("编成页没有 %q：%q", s, tt.Texts())
		}
	}
}

// 「重新生成」带上模式（按这个模式的排行榜选）和 SP 卡数量。
func TestReplanPassesModeAndSP(t *testing.T) {
	h := plugintest.New(map[string]string{"plan show": planJSON, "catalog lookup": `{"items":{}}`, "catalog sprite": `{"path":""}`,
		"plan formation": `{"ok":true}`, "info formations": `{"items":[]}`})
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 900, 1600)
	tt.Frame()
	if err := plugintest.ClickButton(tt, "重新生成"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	var got string
	for _, c := range h.Calls {
		if strings.HasPrefix(strings.Join(c, " "), "plan formation") {
			got = strings.Join(c, " ")
		}
	}
	if !strings.Contains(got, "--mode hajime --sp-main 2 --sp-sub 1") {
		t.Errorf("重新生成：%q", got)
	}
}

// 自检：编成页的模式缺省跟着现在的方案走（原来缺省是初，H.I.F 的方案点「重新生成」会出一份初的）。
func TestReplanModeFollowsCurrentPlan(t *testing.T) {
	h := plugintest.New(map[string]string{"plan show": strings.Replace(planJSON, `"created"`, `"mode":"hif","created"`, 1),
		"catalog lookup": `{"items":{}}`, "catalog sprite": `{"path":""}`, "plan formation": `{"ok":true}`, "info formations": `{"items":[]}`})
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 900, 1600)
	tt.Frame()
	tt.Frame()
	if err := plugintest.ClickButton(tt, "重新生成"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	var got string
	for _, c := range h.Calls {
		if strings.HasPrefix(strings.Join(c, " "), "plan formation") {
			got = strings.Join(c, " ")
		}
	}
	if !strings.Contains(got, "--mode hif") || !tt.HasText("游戏里的编成位（H.I.F）") {
		t.Errorf("模式没跟着方案：%q", got)
	}
}

// 11-30 界面美化：没有方案时「生成方案」是主按钮（没选偶像时灰掉、写原因），「写入游戏」降成描边；读方案出错有「再读一次」。
func TestPlanPagePolish(t *testing.T) {
	h := plugintest.New(map[string]string{"catalog lookup": `{"items":{}}`, "catalog sprite": `{"path":""}`})
	h.Resp["plan show"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "not_found", Message: "还没有编成方案"}}
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 900, 1600)
	tt.Frame()
	tt.Frame()
	if !tt.HasText("没读到编成方案") || !tt.HasText("再读一次") {
		t.Fatalf("出错要给下一步：%q", tt.Texts())
	}
	if !tt.HasText("生成方案") || !tt.HasText("先在上面选一张偶像卡") {
		t.Errorf("没方案时主按钮是生成方案、写原因：%q", tt.Texts())
	}
}

// 改后 critique P1：还没生成过方案（CLI 的 no_plan）是空状态，引导去生成，不画成红色出错、不给「再读一次」；
// 没方案时没有「写入游戏」，有方案时「写入游戏」紧跟在方案下面（在「重新生成方案」之前）。
func TestPlanEmptyStateAndWriteNextToPlan(t *testing.T) {
	h := plugintest.New(map[string]string{"catalog lookup": `{"items":{}}`, "catalog sprite": `{"path":""}`, "info formations": `{"items":[]}`})
	h.Resp["plan show"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "no_plan", Message: "尚未生成编成方案"}}
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 900, 1600)
	tt.Frame()
	tt.Frame()
	if !tt.HasText("还没有编成方案") || tt.HasText("没读到编成方案") || tt.HasText("再读一次") {
		t.Errorf("没方案是空状态，不是出错：%q", tt.Texts())
	}
	if _, ok := tt.AccessByRole(ui.RoleButton, "写入游戏"); ok {
		t.Error("没方案时不给「写入游戏」")
	}
	n := 0
	for _, c := range h.Calls {
		if strings.Join(c, " ") == "plan show" {
			n++
		}
	}
	if n != 1 {
		t.Errorf("没方案时不要每帧重读：读了 %d 次", n)
	}

	h2 := plugintest.New(map[string]string{"plan show": planJSON, "catalog lookup": `{"items":{}}`, "catalog sprite": `{"path":""}`, "info formations": `{"items":[]}`})
	p2 := New()
	tt2 := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p2.Panel(c, h2, "") }), 900, 3000)
	tt2.Frame()
	tt2.Frame()
	w, ok1 := tt2.AccessByRole(ui.RoleButton, "写入游戏")
	g, ok2 := tt2.Find("重新生成方案")
	if !ok1 || !ok2 || w.Bounds.Y > g.Y {
		t.Errorf("有方案时「写入游戏」紧跟方案（在重新生成之前）：%v %v", w.Bounds, g)
	}
}

// #270 审查：面板显示「还没有方案」时对话里生成了一份，方案卡出现就重读一次（每张卡只一次）；读出别的错时显示错误和「再读一次」；
// 没方案时「生成设置」缺省展开、但用户能收起。
func TestPlanNoPlanRefreshAndErrors(t *testing.T) {
	h := plugintest.New(map[string]string{"catalog lookup": `{"items":{}}`, "catalog sprite": `{"path":""}`, "info formations": `{"items":[]}`})
	h.Resp["plan show"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "no_plan", Message: "尚未生成编成方案"}}
	p := New()
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p.Panel(c, h, "") }), 900, 3000)
	tt.Frame()
	tt.Frame()
	if !tt.HasText("还没有编成方案") {
		t.Fatalf("先是空状态：%q", tt.Texts())
	}
	// 生成设置缺省展开，能收起
	if !tt.HasText("SP 卡至少：主属性") {
		t.Errorf("没方案时生成设置缺省展开：%q", tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "生成设置"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	tt.Frame()
	if tt.HasText("SP 卡至少：主属性") {
		t.Error("用户收起后要收得起来")
	}
	if err := plugintest.ClickButton(tt, "刷新"); err != nil { // 收起后点刷新（还是没方案）：仍收着（#270 复审）
		t.Fatal(err)
	}
	tt.Frame()
	tt.Frame()
	if tt.HasText("SP 卡至少：主属性") {
		t.Error("收起后刷新不该重新展开")
	}
	shows := func() int {
		n := 0
		for _, c := range h.Calls {
			if strings.Join(c, " ") == "plan show" {
				n++
			}
		}
		return n
	}
	// 对话里出了方案卡（这时 CLI 还说 no_plan）：只重读一次，不每帧读
	var card map[string]any
	_ = json.Unmarshal([]byte(planJSON), &card)
	cardView := p.Cards["formation"]
	ct := ui.NewTester(func(c *ui.Context) { cardView(c, h, plugin.Card{"type": "formation", "plan": card}) }, 700, 900)
	ct.Frame()
	before := shows()
	for i := 0; i < 3; i++ {
		ct.Frame()
		tt.Frame()
	}
	if got := shows() - before; got != 1 {
		t.Errorf("同一张方案卡只触发一次重读：读了 %d 次", got)
	}
	// 再来一张更新的卡，这回读到了方案
	h.Resp["plan show"] = hiroapi.Result{OK: true, Data: []byte(strings.Replace(planJSON, "2026-11-23 20:00", "2026-11-25 09:00", 1))}
	card["created"] = "2026-11-25 09:00"
	ct.Frame()
	tt.Frame()
	tt.Frame()
	if tt.HasText("还没有编成方案") || !tt.HasText("生成时间 2026-11-25 09:00") {
		t.Errorf("对话里生成后面板要读回来：%q", tt.Texts())
	}

	// 没方案 → 刷新时读出别的错：显示错误和「再读一次」
	h2 := plugintest.New(map[string]string{"catalog lookup": `{"items":{}}`, "catalog sprite": `{"path":""}`, "info formations": `{"items":[]}`})
	h2.Resp["plan show"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "no_plan", Message: "尚未生成编成方案"}}
	p2 := New()
	tt2 := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { p2.Panel(c, h2, "") }), 900, 3000)
	tt2.Frame()
	tt2.Frame()
	h2.Resp["plan show"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "plan_unreadable", Message: "方案文件读不出来", Hint: "重新生成会覆盖它；要留着先备份 /x/formation-plan.json"}}
	if err := plugintest.ClickButton(tt2, "刷新"); err != nil {
		t.Fatal(err)
	}
	tt2.Frame()
	tt2.Frame()
	if !tt2.HasText("方案文件读不出来") || !tt2.HasText("要留着先备份 /x/formation-plan.json") || !tt2.HasText("再读一次") || tt2.HasText("还没有编成方案") {
		t.Errorf("读出别的错要显示错误：%q", tt2.Texts())
	}
}

// #270 审查：没方案时（比如生成之后）重读读出别的错：不再算「没方案」，错误显示出来。
func TestPlanLoadErrorClearsNoPlan(t *testing.T) {
	h := plugintest.New(map[string]string{})
	h.Resp["plan show"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "io", Message: "方案文件读不出来"}}
	s := &state{noPlan: true}
	s.load(h)
	if s.noPlan || s.err == "" {
		t.Errorf("读出别的错：noPlan=%v err=%q", s.noPlan, s.err)
	}
}

// #270 复审：方案读不出来时，给 AI 的上下文不说「还没有方案」（否则会引导重新生成、把坏文件覆盖掉）。
func TestSummaryTextUnreadable(t *testing.T) {
	h := plugintest.New(map[string]string{})
	h.Resp["plan show"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "plan_unreadable", Message: "编成方案文件读不出来", Hint: "重新生成会覆盖它"}}
	if got := summaryText(context.Background(), h); strings.Contains(got, "还没有") || !strings.Contains(got, "读不出来") {
		t.Errorf("读不出来：%q", got)
	}
	h.Resp["plan show"] = hiroapi.Result{OK: false, Error: &hiroapi.CliError{Code: "no_plan", Message: "尚未生成编成方案"}}
	if got := summaryText(context.Background(), h); got != "还没有编成方案。" {
		t.Errorf("没方案：%q", got)
	}
}

// CodeRabbit #306：空位被更高的缺卡占了时，单独拿到这张也能放进空位，不写「排不进」
func TestMemDestAloneFillsEmpty(t *testing.T) {
	zh := func(id, ja string) string { return ja }
	if got := memDest(memMiss{AloneFills: true}, zh); got != "只拿到它时放进空位（上面几张也拿到的话排不进）" {
		t.Errorf("AloneFills：%q", got)
	}
	if got := memDest(memMiss{}, zh); got != "比方案里的卡使用率都低，拿到也排不进" {
		t.Errorf("都不是：%q", got)
	}
}
