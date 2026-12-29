package settings

import (
	"image/png"
	"os"
	"path/filepath"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// 设了 HIRO_PREVIEW_OUT 才画：设置 → 培育 → 高级「查找与扫描」（界面验收用，PNG 不进仓库）
func TestPreviewScanSection(t *testing.T) {
	out := os.Getenv("HIRO_PREVIEW_OUT")
	if out == "" {
		t.Skip("没设 HIRO_PREVIEW_OUT")
	}
	f := &fake{s: Settings{Provider: "deepseek", Model: "deepseek-flash", HasKey: true, WizardDone: true}, secrets: map[string]string{}, ready: true}
	p := New(f.deps()).Plugin()
	h := plugintest.New(map[string]string{})
	tt := ui.NewTester(func(c *ui.Context) { p.Panel(c, h, "produce") }, 640, 2800)
	tt.SetScale(2)
	tt.Frame()
	_ = tt.Click("高级 · 查找与扫描")
	tt.Frame()
	_ = os.MkdirAll(out, 0o755)
	w, err := os.Create(filepath.Join(out, "settings-scan.png"))
	if err != nil {
		t.Fatal(err)
	}
	defer w.Close()
	_ = png.Encode(w, tt.Image())
}
