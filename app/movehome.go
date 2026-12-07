package main

// 换数据目录（设计稿 docs/ryugi/specs/2026-12-07-data-dir-setting-design.md 2.2）：
// 存储空间页选好文件夹、确认后，先挡住别的 hiro 调用、关后台服务（数据库、日志不再写），再跑 hiro storage move-home
// （复制、核对、改写运行环境路径），成功就把 HIRO_HOME 换成新目录重启初星助手；失败原样返回原因，旧目录不动、程序照常用。

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"time"

	"github.com/egoist/mygo"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
)

type homeMover struct {
	Home    string // 现在的数据目录
	Default string // 不设 HIRO_HOME 时会用的目录：和 Home 一样才改指向文件（自定义 HIRO_HOME 的验收环境不动默认那份）
	// Hold 挡住 / 放开别的 hiro 调用（搬的途中不能把后台服务又拉起来）
	Hold     func(on bool)
	Shutdown func()
	// WaitGone 等后台服务真的退出（service.lock 放开）；nil = 不等。等不到就不搬（终审 Important 6）
	WaitGone func() bool
	// AppDir 是 Windows 安装目录：交给命令行，数据只许放在它下面的 data（别处卸载时会被删，终审 Important 4）
	AppDir   string
	Run      func(ctx context.Context, args []string) hiroapi.Result
	Relaunch func(newHome string)
}

func (m homeMover) Move(ctx context.Context, dest string, deleteOld bool) error {
	args := []string{"storage", "move-home", dest}
	if m.Home == m.Default {
		args = append(args, "--write-pointer")
	}
	if deleteOld {
		args = append(args, "--delete-old")
	}
	if m.AppDir != "" {
		args = append(args, "--app-dir", m.AppDir)
	}
	m.Hold(true)
	m.Shutdown()
	if m.WaitGone != nil && !m.WaitGone() {
		m.Hold(false)
		return errors.New("后台服务没停下来，没有搬（数据目录没动）。稍等一会儿再试，或者重启初星助手后再换")
	}
	var out struct {
		To string `json:"to"`
	}
	if err := m.Run(ctx, args).Decode(&out); err != nil {
		m.Hold(false)
		return err
	}
	if out.To == "" {
		out.To = dest
	}
	m.Relaunch(out.To)
	return nil
}

// newHomeMover 接上真的服务、命令行和重启。
func newHomeMover(home string, h *Hiro) homeMover {
	def, _ := resolveHome(homeEnv{SysDir: systemHomeDir(), ExeDir: exeDir(), GOOS: runtime.GOOS})
	app := ""
	if runtime.GOOS == "windows" {
		app = exeDir()
	}
	return homeMover{
		Home:     home,
		Default:  def,
		AppDir:   app,
		Hold:     func(on bool) { h.upgrading.Store(on) },
		Shutdown: func() { shutdownService(10 * time.Second) },
		WaitGone: func() bool { return waitServiceGone(home, 15*time.Second) },
		Run:      func(ctx context.Context, args []string) hiroapi.Result { return h.run(ctx, args, nil) },
		Relaunch: func(newHome string) {
			_ = os.Setenv("HIRO_HOME", newHome) // relaunchArgs 带 --hiro-home=新目录
			mygo.App.Relaunch(relaunchArgs()...)
		},
	}
}

// pickFolder 弹系统的选文件夹对话框（要在后台线程调：mygo 把对话框交给主线程、在这里等结果）；取消返回 ""。
func pickFolder() (string, error) {
	paths, err := mygo.Dialog.Open(mygo.OpenDialogOptions{Title: "选一个放数据的文件夹", ButtonLabel: "放这里", Directory: true, CreateDirectories: true})
	if err != nil || len(paths) == 0 {
		return "", err
	}
	return paths[0], nil
}

// 搬家时勾了「搬完删除旧目录」：命令行在新目录留待删标记（当场删不掉：界面开着旧目录的日志、跑命令的 python 也在旧 .venv 里，
// 终审 Important 2），新进程启动时在这里删。删不掉就留一句提示（存储空间页显示），不挡启动。
const (
	pendingDeleteFile = ".pending-delete-old.json" // 同 hiro.cli.storage.PENDING_DELETE
	moveNoteFile      = "move-old-left.txt"        // 存储空间页读它（plugins/settings/storage.go）
)

// finishRetryWait：旧进程刚退出时文件可能还没放开，删不掉隔一会儿再试（测试里换成 0）。
var finishRetryWait = time.Second

func finishHomeMove(home string, removeAll func(string) error) {
	markPath := filepath.Join(home, pendingDeleteFile)
	raw, err := os.ReadFile(markPath)
	if err != nil {
		return
	}
	_ = os.Remove(markPath)
	var mark struct {
		Old         string `json:"old"`
		KeepPointer bool   `json:"keep_pointer"`
	}
	if json.Unmarshal(raw, &mark) != nil || mark.Old == "" || filepath.Clean(mark.Old) == filepath.Clean(home) {
		return
	}
	del := func() error {
		if !mark.KeepPointer {
			return removeAll(mark.Old)
		}
		entries, err := os.ReadDir(mark.Old) // 旧目录是系统目录：指向文件 location.json 留着
		if err != nil {
			return err
		}
		for _, e := range entries {
			if e.Name() == homePointerFile {
				continue
			}
			if err := removeAll(filepath.Join(mark.Old, e.Name())); err != nil {
				return err
			}
		}
		return nil
	}
	for i := 0; ; i++ {
		if err = del(); err == nil {
			return
		}
		if i >= 4 {
			break
		}
		time.Sleep(finishRetryWait)
	}
	note := fmt.Sprintf("旧的数据目录 %s 没删干净（%v）。数据已经在新位置了，可以关掉初星助手后手动删掉它。", mark.Old, err)
	_ = os.WriteFile(filepath.Join(home, moveNoteFile), []byte(note), 0o644)
}
