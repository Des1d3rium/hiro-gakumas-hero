package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
)

// 换数据目录（设计稿 2026-12-07-data-dir-setting-design.md 2.2）：停服务 → hiro storage move-home → 重启到新目录。

type moverLog struct {
	steps    []string
	args     []string
	relaunch string
	held     []bool
}

func testMover(l *moverLog, home, def string, r hiroapi.Result) homeMover {
	return homeMover{
		Home:    home,
		Default: def,
		Hold:    func(on bool) { l.held = append(l.held, on) },
		Shutdown: func() {
			l.steps = append(l.steps, "shutdown")
		},
		Run: func(_ context.Context, args []string) hiroapi.Result {
			l.steps = append(l.steps, "run")
			l.args = args
			return r
		},
		Relaunch: func(h string) {
			l.steps = append(l.steps, "relaunch")
			l.relaunch = h
		},
	}
}

func okResult(to string) hiroapi.Result {
	raw, _ := json.Marshal(map[string]any{"to": to, "deleted_old": true})
	return hiroapi.Result{OK: true, Data: raw}
}

func TestMoveHomeDefaultWritesPointerAndRelaunches(t *testing.T) {
	l := &moverLog{}
	m := testMover(l, `C:\Users\x\AppData\Roaming\hiro-console`, `C:\Users\x\AppData\Roaming\hiro-console`, okResult(`D:\data`))
	if err := m.Move(context.Background(), `D:\data`, true); err != nil {
		t.Fatal(err)
	}
	if strings.Join(l.steps, ",") != "shutdown,run,relaunch" {
		t.Fatalf("顺序不对：%v", l.steps)
	}
	if got := strings.Join(l.args, " "); got != `storage move-home D:\data --write-pointer --delete-old` {
		t.Fatalf("参数：%q", got)
	}
	if l.relaunch != `D:\data` || len(l.held) != 1 || !l.held[0] {
		t.Fatalf("重启到 %q，hold %v", l.relaunch, l.held)
	}
}

// 自定义 HIRO_HOME 的环境（验收环境）：不改指向文件，免得默认的那一份数据被它换走。
func TestMoveHomeCustomHomeLeavesPointer(t *testing.T) {
	l := &moverLog{}
	m := testMover(l, "/tmp/g1r11", "/Users/x/Library/Application Support/hiro-console", okResult("/tmp/new"))
	if err := m.Move(context.Background(), "/tmp/new", false); err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(l.args, " "); got != "storage move-home /tmp/new" {
		t.Fatalf("参数：%q", got)
	}
}

func TestMoveHomeFailureKeepsAppAndReleases(t *testing.T) {
	l := &moverLog{}
	fail := hiroapi.Result{Error: &hiroapi.CliError{Code: "no_space", Message: "新位置所在的盘只剩 0.1 GB"}}
	m := testMover(l, "/a", "/a", fail)
	err := m.Move(context.Background(), "/b", false)
	if err == nil || !strings.Contains(err.Error(), "只剩 0.1 GB") {
		t.Fatalf("err %v", err)
	}
	if l.relaunch != "" || strings.Contains(strings.Join(l.steps, ","), "relaunch") {
		t.Fatal("失败不重启")
	}
	if len(l.held) != 2 || l.held[1] {
		t.Fatalf("失败要放开 hold：%v", l.held)
	}
}

// 终审 Important 6：关服务只是发了个请求，要等它真的退出（service.lock 放开）才能搬。
func TestMoveHomeWaitsForServiceToExit(t *testing.T) {
	l := &moverLog{}
	m := testMover(l, "/a", "/a", okResult("/b"))
	m.WaitGone = func() bool { return false }
	err := m.Move(context.Background(), "/b", false)
	if err == nil || !strings.Contains(err.Error(), "后台服务") {
		t.Fatalf("err %v", err)
	}
	if strings.Contains(strings.Join(l.steps, ","), "run") || l.held[len(l.held)-1] {
		t.Fatalf("没停下来不搬、放开 hold：%v %v", l.steps, l.held)
	}
}

// 终审 Important 4：把安装目录交给命令行，数据只许放在 <安装目录>/data。
func TestMoveHomePassesAppDir(t *testing.T) {
	l := &moverLog{}
	m := testMover(l, "/a", "/a", okResult("/b"))
	m.AppDir = `C:\Programs\初星助手`
	if err := m.Move(context.Background(), "/b", false); err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(l.args, " "); got != `storage move-home /b --write-pointer --app-dir C:\Programs\初星助手` {
		t.Fatalf("参数：%q", got)
	}
}

// 终审 Important 2：旧目录在新进程启动时删（旧进程开着日志、python 在旧 .venv 里，当场删不掉）。
func TestFinishHomeMoveDeletesOldKeepingPointer(t *testing.T) {
	root := t.TempDir()
	home, old := filepath.Join(root, "new"), filepath.Join(root, "old")
	for _, d := range []string{home, filepath.Join(old, "jobs")} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	for _, f := range []string{filepath.Join(old, "hiro.db"), filepath.Join(old, "location.json"), filepath.Join(old, "jobs", "x")} {
		if err := os.WriteFile(f, []byte("x"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	mark, _ := json.Marshal(map[string]any{"old": old, "keep_pointer": true})
	if err := os.WriteFile(filepath.Join(home, pendingDeleteFile), mark, 0o644); err != nil {
		t.Fatal(err)
	}
	finishHomeMove(home, os.RemoveAll)
	left, _ := os.ReadDir(old)
	if len(left) != 1 || left[0].Name() != "location.json" {
		t.Fatalf("旧目录应只剩指向文件：%v", left)
	}
	if _, err := os.Stat(filepath.Join(home, pendingDeleteFile)); err == nil {
		t.Fatal("删完要去掉待删标记")
	}
}

func TestFinishHomeMoveFailureLeavesNote(t *testing.T) {
	root := t.TempDir()
	home, old := filepath.Join(root, "new"), filepath.Join(root, "old")
	_ = os.MkdirAll(home, 0o755)
	_ = os.MkdirAll(old, 0o755)
	_ = os.WriteFile(filepath.Join(old, "hiro.db"), []byte("x"), 0o644)
	mark, _ := json.Marshal(map[string]any{"old": old, "keep_pointer": false})
	_ = os.WriteFile(filepath.Join(home, pendingDeleteFile), mark, 0o644)
	old0 := finishRetryWait
	finishRetryWait = 0
	defer func() { finishRetryWait = old0 }()
	finishHomeMove(home, func(string) error { return errors.New("另一个程序正在使用此文件") })
	note, err := os.ReadFile(filepath.Join(home, moveNoteFile))
	if err != nil || !strings.Contains(string(note), old) || !strings.Contains(string(note), "另一个程序") {
		t.Fatalf("要留提示：%q %v", note, err)
	}
}
