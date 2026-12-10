package main

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

// askHiro 是一个假 hiro：run start 回「要不要升级支援卡」（N278 PR 3 的 support_upgrade_ask，带 data）。
func askHiro(t *testing.T) *Hiro {
	t.Helper()
	dir := t.TempDir()
	p := filepath.Join(dir, "hiro")
	script := `#!/bin/sh
case "$1 $2" in
  "run start") echo '{"ok":false,"error":{"code":"support_upgrade_ask","message":"发现了更好的支援卡，是否将支援卡升级？","hint":"h","data":{"items":[{"support_card_id":"s_card-3-0070","name":"光に向かって","rarity":"SSR","level_now":1,"level_target":60,"pt":207700}],"pt_total":207700,"pt_have":null,"args":["daily"]}}}'; exit 1 ;;
  "run status") echo '{"ok":true,"data":{"current":null,"recent":[]}}' ;;
  *) echo '{"ok":false,"error":{"code":"unknown_command","message":"?"}}'; exit 2 ;;
esac
`
	if err := os.WriteFile(p, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	return &Hiro{Command: []string{p}}
}

// N278：agent 发起开局、CLI 问要不要升级支援卡时，对话里出问卡（玩家点按钮决定），这一轮就此结束：
// 模型不能在同一轮里自己带 --support-upgrade 重发（重发出的确认卡在「全自动」下会被直接开始，等于替玩家选了）。
func TestAgentRunStartSupportUpgradeAskBecomesCard(t *testing.T) {
	srv, reqs := fakeLLM(t,
		`{"role":"assistant","content":"","tool_calls":[{"id":"c1","type":"function","function":{"name":"run_start","arguments":"{\"kind\":\"daily\"}"}}]}`)
	r, err := newTestAgent(askHiro(t), srv.URL).Ask(context.Background(), nil, "开一局")
	if err != nil {
		t.Fatal(err)
	}
	if len(*reqs) != 1 {
		t.Errorf("出了问卡这一轮就该结束，模型又被问了 %d 次", len(*reqs)-1)
	}
	if len(r.Cards) != 1 || r.Cards[0]["type"] != "support_upgrade" || r.Cards[0]["status"] != "waiting" {
		t.Fatalf("cards %v", r.Cards)
	}
	if r.Text == "" {
		t.Error("模型没说话时也要有一句，下一轮的对话历史里才知道问过")
	}
}

// 用命令行 agent（HIRO_ACTION 行）发起的开局同样出问卡。
func TestCLIAgentActionSupportUpgradeAskBecomesCard(t *testing.T) {
	dir := t.TempDir()
	agentBin := filepath.Join(dir, "claude")
	_ = os.WriteFile(agentBin, []byte("#!/bin/sh\necho '好的。'\necho 'HIRO_ACTION: run start daily'\n"), 0o755)
	c := CLIAgent{Kind: "claude", Bin: agentBin, Hiro: askHiro(t), Home: dir}
	r, err := c.Ask(context.Background(), nil, "开一局")
	if err != nil {
		t.Fatal(err)
	}
	if len(r.Cards) != 1 || r.Cards[0]["type"] != "support_upgrade" {
		t.Fatalf("cards %v", r.Cards)
	}
}
