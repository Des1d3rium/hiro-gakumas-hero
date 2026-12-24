package settings

import (
	"testing"

	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// 选拔任务勾了接着打本战：选拔结束不触发「跑完关游戏」（服务马上开本战任务）。
func TestChainsToMain(t *testing.T) {
	cases := []struct {
		params map[string]any
		want   bool
	}{
		{map[string]any{"mode": "qualify", "then_main": true}, true},
		{map[string]any{"then_main": true}, true},
		{map[string]any{"mode": "qualify"}, false},
		{map[string]any{"mode": "main", "chained": true}, false},
	}
	for _, c := range cases {
		if got := chainsToMain(&plugin.Job{Kind: "hif", Params: c.params}); got != c.want {
			t.Errorf("%v：%v", c.params, got)
		}
	}
	if chainsToMain(&plugin.Job{Kind: "hajime", Params: map[string]any{"then_main": true}}) {
		t.Error("只有 hif")
	}
}

// 连跑还没到第 N 局：这一局结束不触发「跑完关游戏 / 关助手」（服务马上开下一局）。
func TestRepeatsNext(t *testing.T) {
	cases := []struct {
		params map[string]any
		want   bool
	}{
		{map[string]any{"times": 3.0}, true},
		{map[string]any{"times": 3.0, "round": 2.0}, true},
		{map[string]any{"times": 3.0, "round": 3.0}, false},
		{map[string]any{"times": 1.0}, false},
		{map[string]any{}, false},
		{map[string]any{"mode": "main", "again": map[string]any{"times": 2.0}}, true},
		{map[string]any{"mode": "main", "again": map[string]any{"times": 2.0, "round": 2.0}}, false},
	}
	for _, c := range cases {
		if got := repeatsNext(&plugin.Job{Kind: "hif", Params: c.params}); got != c.want {
			t.Errorf("%v：%v", c.params, got)
		}
	}
}
