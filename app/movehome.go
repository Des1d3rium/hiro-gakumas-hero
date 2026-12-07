package main

// 换数据目录（设计稿 docs/ryugi/specs/2026-12-07-data-dir-setting-design.md 2.2）：
// 存储空间页选好文件夹、确认后，先挡住别的 hiro 调用、关后台服务（数据库、日志不再写），再跑 hiro storage move-home
// （复制、核对、改写运行环境路径），成功就把 HIRO_HOME 换成新目录重启初星助手；失败原样返回原因，旧目录不动、程序照常用。

import (
	"context"
	"os"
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
	m.Hold(true)
	m.Shutdown()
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
	return homeMover{
		Home:     home,
		Default:  def,
		Hold:     func(on bool) { h.upgrading.Store(on) },
		Shutdown: func() { shutdownService(10 * time.Second) },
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
