package settings

import (
	"image/png"
	"os"
	"path/filepath"
	"testing"

	"github.com/egoist/mygo/ui"
)

// shoot 把现在的画面存进 HIRO_PREVIEW_OUT。
func shoot(t *testing.T, tt *ui.Tester, name string) {
	t.Helper()
	out := os.Getenv("HIRO_PREVIEW_OUT")
	_ = os.MkdirAll(out, 0o755)
	w, err := os.Create(filepath.Join(out, name+".png"))
	if err != nil {
		t.Fatal(err)
	}
	defer w.Close()
	_ = png.Encode(w, tt.Image())
}
