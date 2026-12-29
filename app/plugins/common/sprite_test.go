package common

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// 下载过的小图直接用文件，不起进程（12-27：开局页一屏几十张卡面，每张起一个 Python 进程）；没下载过的才调一次。
func TestSpriteUsesDownloadedFile(t *testing.T) {
	var c Catalog
	h := plugintest.New(map[string]string{"catalog sprite b": `{"path": "/x/b.webp"}`})
	h.HomeDir = t.TempDir()
	dir := filepath.Join(h.HomeDir, "catalog", "sprites")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(dir, "a.webp")
	if err := os.WriteFile(file, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if got := c.Sprite(h, "a"); got != file || len(h.Calls) != 0 {
		t.Errorf("%q %v", got, h.Calls)
	}
	if got := c.Sprite(h, "b"); got != "/x/b.webp" || c.Sprite(h, "b") != got || len(h.Calls) != 1 {
		t.Errorf("%q %v", got, h.Calls)
	}
	if cachedSprite(h.HomeDir, "../a") != "" {
		t.Error("图名不能带路径")
	}
}

// 偶像头像的名字整批查：不一位起一个进程。
func TestCharactersLookUpNamesOnce(t *testing.T) {
	Shared.Reset()
	h := plugintest.New(map[string]string{
		"info idols":     `{"items":[{"id":"i_card-skin-ttmr-3-001","name":"月村手毬"},{"id":"i_card-skin-hski-3-001","name":"花海咲季"}]}`,
		"catalog lookup": `{"items":{}}`,
	})
	h.HomeDir = t.TempDir()
	var p IdolPicker
	if n := len(p.Characters(h)); n != 2 {
		t.Fatalf("%d 位", n)
	}
	n := 0
	for _, c := range h.Calls {
		if c[0] == "catalog" && c[1] == "lookup" {
			n++
		}
	}
	if n != 1 {
		t.Errorf("查了 %d 次：%v", n, h.Calls)
	}
}
