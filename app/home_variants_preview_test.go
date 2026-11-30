package main

import (
	"context"
	"fmt"
	"image/png"
	"os"
	"path/filepath"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/shell"
)

// 首页三种方案 × 五种状态 × 两种尺寸的预览（界面美化第 1 步，请用户选方案）。设了 HIRO_PREVIEW_OUT 才画。
//
//	HIRO_PREVIEW_OUT=../.temp/polish/home-options HIRO_PREVIEW_ASSETS=../.temp/assets go test -run TestPreviewHomeVariants .
func TestPreviewHomeVariants(t *testing.T) {
	out := os.Getenv("HIRO_PREVIEW_OUT")
	if out == "" {
		t.Skip("没设 HIRO_PREVIEW_OUT")
	}
	t.Setenv("HIRO_CLI", "/usr/bin/true")
	assets := os.Getenv("HIRO_PREVIEW_ASSETS")
	file := func(n string) string {
		if p := filepath.Join(assets, n); assets != "" && exists(p) {
			return p
		}
		return ""
	}
	fktn, ttmr, frame := file("fktn.webp"), file("ttmr.webp"), file("frame.jpg")
	gameOK := shell.HomeCheck{Name: "游戏", Value: "学マス（PlayCover）已连接", OK: true}
	modelOK := shell.HomeCheck{Name: "AI 模型", Value: "DeepSeek · deepseek-flash", OK: true}
	chips := []string{"PLv 65", "AP 87/100", "本月 约 ¥3.24"}
	recent := []shell.HomeRecent{
		{Label: "初 · 藤田ことね（REGULAR）", Kind: "hajime", State: "done", When: "昨天 21:40"},
		{Label: "领日常奖励", Kind: "daily", State: "done", When: "昨天 21:02"},
		{Label: "N.I.A · 月村手毬（PRO）", Kind: "nia", State: "done", When: "11-28"},
	}
	start := shell.HomeEntry{Label: "开始培育", Sub: "上次：初 · 藤田ことね · 昨天", Art: fktn, Attr: "Da"}
	daily := shell.HomeEntry{Label: "领日常奖励", Sub: "已选 6 项：活动费、礼物、工作派遣、竞赛…", Icon: kit.IcSparkles}
	more := []shell.HomeAct{{Label: "去开局页选模式、偶像和难度"}, {Label: "扫描支援卡、回忆"}}
	states := map[string]func() *shell.HomeModel{
		"1-setup": func() *shell.HomeModel {
			s, d := start, daily
			s.Hint, d.Hint = "先连上游戏", "先连上游戏"
			s.Art, s.Sub = "", ""
			s.Icon = kit.IcPlay
			return &shell.HomeModel{State: shell.HomeSetup, Title: "制作人，欢迎", Start: s, Daily: d, More: more,
				Checks: []shell.HomeCheck{
					{Name: "连接游戏", Value: "没找到游戏窗口：打开学マス并停在首页，Mac 需在 PlayCover 里启用 maaTools", Fix: "检测连接"},
					{Name: "AI 模型", Value: "认不出的画面交给 AI 处理；不填也能按规则打", Fix: "去填 Key", Option: true},
				}}
		},
		"2-idle": func() *shell.HomeModel {
			return &shell.HomeModel{State: shell.HomeIdle, Title: "制作人，今天也来培育吧", Chips: chips, Checks: []shell.HomeCheck{gameOK, modelOK},
				Idol: shell.HomeIdol{Art: fktn, Attr: "Da", Name: "藤田ことね"}, Start: start, Daily: daily, More: more, Recent: recent}
		},
		"3-running": func() *shell.HomeModel {
			s, d := start, daily
			s.Hint, d.Hint = "任务进行中，跑完再开始", "任务进行中，可以先勾选要做的项"
			return &shell.HomeModel{State: shell.HomeRunning, Title: "制作人，今天也来培育吧", Chips: chips, Checks: []shell.HomeCheck{gameOK, modelOK},
				Idol:  shell.HomeIdol{Art: ttmr, Attr: "Vo", Name: "月村手毬", Frame: frame},
				Live:  &shell.HomeLive{Title: "初 · 月村手毬（REGULAR）", Phase: "第 5 步 · 商店（第 9 周）", Detail: "P 点数 241：买「青汁」，下周考试前回体力", Source: "gnrpa", Elapsed: "12 分钟", Progress: 0.42},
				Start: s, Daily: d, More: more, Recent: recent[1:]}
		},
		"4-failed": func() *shell.HomeModel {
			return &shell.HomeModel{State: shell.HomeFailed, Title: "制作人，今天也来培育吧", Chips: chips, Checks: []shell.HomeCheck{gameOK, modelOK},
				Idol: shell.HomeIdol{Art: fktn, Attr: "Da", Name: "藤田ことね"},
				Alert: &shell.HomeAlert{Title: "领日常奖励没做完", Reason: "领礼物后 60 秒没回到首页，可能弹出了没认出来的窗口。已领：活动费。", When: "今天 10:12 · 第 2 项「礼物」时停下",
					Next: []shell.HomeAct{{Label: "重新领日常奖励"}, {Label: "查看出错经过"}}},
				Start: start, Daily: daily, More: more,
				Recent: append([]shell.HomeRecent{{Label: "领日常奖励", Kind: "daily", State: "failed", When: "今天 10:12"}}, recent[:2]...)}
		},
		"5-pending": func() *shell.HomeModel {
			return &shell.HomeModel{State: shell.HomePending, Title: "制作人，今天也来培育吧", Chips: chips, Checks: []shell.HomeCheck{gameOK, modelOK},
				Idol: shell.HomeIdol{Art: ttmr, Attr: "Vo", Name: "月村手毬"},
				Alert: &shell.HomeAlert{Title: "有 1 件事等你确认", Reason: "AI 助手准备开一局「初」：月村手毬 · REGULAR，会用掉 1 次培育。", When: "在 AI 助手对话「帮我用手毬打一把初」里",
					Next: []shell.HomeAct{{Label: "去确认"}, {Label: "不开了"}}},
				Start: start, Daily: daily, More: more, Recent: recent}
		},
	}
	for _, v := range []string{"A", "B", "C"} {
		for name, model := range states {
			for _, sz := range [][2]int{{1280, 800}, {960, 640}} {
				home := t.TempDir()
				a := &Assistant{Home: home, Keys: fileKeys{Path: filepath.Join(home, "model-keys.json")}}
				_ = a.Save(Settings{Provider: "deepseek", Model: "deepseek-flash", WizardDone: true}, "sk-preview-not-real")
				run := &shell.SyncRunner{}
				setup := name == "1-setup"
				app := buildApp(appDeps{Home: home, Call: func(_ context.Context, args []string) hiroapi.Result {
					if len(args) > 0 && args[0] == "doctor" { // 侧栏底部的游戏连接和首页一致
						if setup {
							return hiroapi.Result{OK: true, Data: []byte(`{"items":[{"id":"platform","ok":false,"detail":"没找到游戏窗口"}]}`)}
						}
						return hiroapi.Result{OK: true, Data: []byte(`{"items":[{"id":"platform","ok":true,"detail":"学マス（PlayCover）：已连上"}]}`)}
					}
					return hiroapi.Result{OK: true, Data: []byte(`{}`)}
				}, Assistant: a, Bootstrap: &Bootstrap{Home: home, Hiro: &Hiro{}}, Run: run, Ready: func(context.Context) bool { return true },
					HomePreview: model, HomeVariant: v})
				tt := ui.NewTester(app.View, sz[0], sz[1])
				tt.SetScale(2)
				for i := 0; i < 4; i++ {
					tt.Frame()
					run.Drain()
				}
				tt.Frame()
				dir := filepath.Join(out, v, fmt.Sprintf("%dx%d", sz[0], sz[1]))
				_ = os.MkdirAll(dir, 0o755)
				f, err := os.Create(filepath.Join(dir, name+".png"))
				if err != nil {
					t.Fatal(err)
				}
				_ = png.Encode(f, tt.Image())
				f.Close()
			}
		}
	}
}
