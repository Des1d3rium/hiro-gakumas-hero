package settings

import (
	"image/color"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// #267 审查：设置与向导美化之后补的测试（原来改回去也全绿的几处）。

// 不要 Key 的三种（Codex / Claude 命令行、不使用模型）：「下一步」能点，点了把选择存下来再往下走（去掉「保存」后这三种原来存不下来）。
func TestWizardModelNoKeyProvidersSaveAndAdvance(t *testing.T) {
	for _, prov := range []string{"none", "codex", "claude"} {
		f := &fake{secrets: map[string]string{}, ready: true}
		h := plugintest.New(map[string]string{"doctor": `{"items":[]}`})
		s, tt := wizardAt(t, f, h, 3)
		s.provider, s.key = prov, ""
		tt.Frame()
		if tt.HasText("先粘贴 API Key") {
			t.Errorf("%s：不要 Key，不该叫人粘 Key：%q", prov, tt.Texts())
		}
		if err := plugintest.ClickButton(tt, "下一步"); err != nil {
			t.Fatalf("%s：%v", prov, err)
		}
		tt.Frame()
		if f.s.Provider != prov || s.step != 4 {
			t.Errorf("%s：要存下选择并进下一步：存的 %q，第 %d 步", prov, f.s.Provider, s.step)
		}
	}
}

// 要 Key 又没填：「下一步」灰着点不动，原因写在按钮行上面（不和按钮挤一行）。
func TestWizardModelNextDisabledWithoutKey(t *testing.T) {
	f := &fake{secrets: map[string]string{}, ready: true}
	h := plugintest.New(map[string]string{"doctor": `{"items":[]}`})
	s, tt := wizardAt(t, f, h, 3)
	s.provider, s.key = "deepseek", ""
	tt.Frame()
	_ = plugintest.ClickButton(tt, "下一步")
	tt.Frame()
	if s.step != 3 {
		t.Errorf("没填 Key 不能往下走：第 %d 步", s.step)
	}
	note, ok1 := tt.Find("先粘贴 API Key，或点「跳过」")
	next, ok2 := tt.Find("下一步")
	if !ok1 || !ok2 || note.Y+note.H > next.Y {
		t.Errorf("原因要在按钮行上面：%v %v", note, next)
	}
}

// 第 2 步已连上：「重新检测」是次按钮，「下一步」是主按钮；没连上时「检测连接」是主按钮。连接那一行不写侧栏的「（点击重试）」。
func TestWizardConnectButtons(t *testing.T) {
	f := &fake{secrets: map[string]string{}, ready: true}
	h := plugintest.New(map[string]string{"doctor": `{"items":[]}`, "doctor --probe": `{"items":[{"id":"platform","ok":false,"detail":"没找到游戏窗口"}]}`})
	s, tt := wizardAt(t, f, h, 1)
	for i := 0; i < 3; i++ {
		tt.Frame()
	}
	for _, x := range tt.Texts() {
		if strings.Contains(x, "点击重试）") {
			t.Errorf("连接那一行点不了，不写「（点击重试）」：%q", x)
		}
	}
	if !isPrimary(t, tt, "检测连接") {
		t.Error("没连上时「检测连接」是主按钮")
	}

	h.Resp["doctor --probe"] = hiroapi.Result{OK: true, Data: []byte(`{"items":[{"id":"platform","ok":true,"detail":"学マス（PlayCover）：已连上"}]}`)}
	s.connectAuto = false // 连上后先别自己往下走（自动前进另有测试）
	s.Probe(h)
	for i := 0; i < 3; i++ {
		tt.Frame()
	}
	if s.step != 1 || !tt.HasText("重新检测") || tt.HasText("检测连接") || tt.HasText("先跳过") {
		t.Fatalf("已连上：第 %d 步 %q", s.step, tt.Texts())
	}
	if !isPrimary(t, tt, "下一步") || isPrimary(t, tt, "重新检测") {
		t.Error("已连上时「下一步」是主按钮、「重新检测」是次按钮")
	}
}

// isPrimary 看按钮底色是不是实色（主按钮；测试器里没有 App 的主题，强调色是默认蓝，App 里是主题橙），
// 次按钮是白底描边。取字左边 9 个点的按钮底。
func isPrimary(t *testing.T, tt *ui.Tester, label string) bool {
	t.Helper()
	r, ok := tt.Find(label)
	if !ok {
		t.Fatalf("没有 %q：%q", label, tt.Texts())
	}
	img := tt.Image()
	sc := float32(img.Bounds().Dx()) / 1280
	px := color.RGBAModel.Convert(img.At(int((r.X-9)*sc), int((r.Y+r.H/2)*sc))).(color.RGBA)
	hi, lo := max(px.R, px.G, px.B), min(px.R, px.G, px.B)
	return hi-lo > 80
}

// 获取 Key 的地址能选中复制。
func TestWizardKeyURLSelectable(t *testing.T) {
	const url = "https://platform.example.com/api_keys"
	f := &fake{secrets: map[string]string{}, ready: true}
	h := plugintest.New(map[string]string{"doctor": `{"items":[]}`})
	d := f.deps()
	d.Providers = func() []Preset { return []Preset{{ID: "deepseek", DefaultModel: "deepseek-chat", KeyURL: url}} }
	s := New(d)
	tt := ui.NewTester(func(c *ui.Context) { s.Gate(c, h) }, 1280, 900)
	tt.Frame()
	s.step, s.provider = 3, "deepseek"
	tt.Frame()
	tt.Frame()
	r, ok := tt.Find("获取地址：" + url)
	if !ok {
		t.Fatalf("没有获取地址：%q", tt.Texts())
	}
	for i := 0; i < 3; i++ {
		tt.ClickAt(r.X+r.W/2, r.Y+r.H/2)
	}
	tt.Key(ui.Cmd, ui.KeyC)
	if !strings.Contains(tt.Clipboard(), url) {
		t.Errorf("获取地址要能选中复制：剪贴板 %q", tt.Clipboard())
	}
}

// 没装游戏数据才出提示块，下一步按能不能装写准；装了不出。
func TestDataMissingCallout(t *testing.T) {
	none := `{"current":{},"latest":{"short":"edc305a"},"update_available":true,"can_update":true,"blocked":null}`
	notChecked := `{"current":{},"latest":{},"update_available":false,"can_update":false,"blocked":null}`
	blocked := `{"current":{},"latest":{"short":"edc305a"},"update_available":true,"can_update":false,"blocked":{"code":"needs_app","message":"要新版初星助手"}}`
	for _, c := range []struct {
		name, check, want string
	}{
		{"能装", none, "点下面的「更新」下载"},
		{"没查到新数据", notChecked, "查到后再点「更新」下载"},
		{"装不了", blocked, "现在这里装不了，原因写在下面"},
		{"装了", dataLatest, ""},
	} {
		tt, _, _ := dataPanel(t, c.check, nil)
		has := tt.HasText("游戏数据还没装")
		if has != (c.want != "") || (c.want != "" && !tt.HasText(c.want)) {
			t.Errorf("%s：提示块 %v，要 %q：%q", c.name, has, c.want, tt.Texts())
		}
	}
}

// 版本与更新：开发构建（没有更新器）、不能自己更新的包，都写清楚为什么不能在这里更新。
func TestUpdateSectionExplainsNoAutoUpdate(t *testing.T) {
	tt, _, _ := dataPanel(t, dataLatest, nil)
	if !tt.HasText("这是本机开发构建：没有发布版本号，也不能在这里自动更新。") {
		t.Errorf("没有更新器：%q", tt.Texts())
	}
	tt, _, _ = dataPanel(t, dataLatest, func(d *Deps) { d.AppUpdate = &fakeUpdater{enabled: false} })
	if !tt.HasText("这个包不能自己更新") {
		t.Errorf("不能自己更新的包：%q", tt.Texts())
	}
}
