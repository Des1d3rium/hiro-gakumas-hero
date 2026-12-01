package main

import "strings"

// elevateParams 是「以管理员身份重新打开」传给 ShellExecute 的参数串：--restart-service，再带上 --hiro-home
// （relaunchArgs，和应用内更新重启同一份）。N129（12-01 Windows 探索）：原来只带 --restart-service，UAC 起的新进程拿不到
// 父进程的环境变量，自定义了 HIRO_HOME（验收环境、探索环境）提权后会落回默认目录，读到另一套数据。
func elevateParams() string {
	args := append([]string{restartServiceFlag}, relaunchArgs()...)
	for i, a := range args {
		args[i] = windowsQuote(a)
	}
	return strings.Join(args, " ")
}

// windowsQuote 按 Windows 命令行（CommandLineToArgvW）的规则给一个参数加引号，同 syscall.EscapeArg（那个只在 Windows 上编译）：
// 没有空格 / 制表符 / 引号的原样返回；否则整体加双引号，引号和紧挨着引号（或结尾）的反斜杠加倍转义。
func windowsQuote(s string) string {
	if s == "" {
		return `""`
	}
	if !strings.ContainsAny(s, " \t\"") {
		return s
	}
	var b strings.Builder
	b.WriteByte('"')
	slashes := 0 // 还没写出去的连续反斜杠
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c == '\\' {
			slashes++
			continue
		}
		if c == '"' {
			b.WriteString(strings.Repeat(`\`, slashes*2+1)) // 引号前的反斜杠加倍，再给引号本身一个
		} else {
			b.WriteString(strings.Repeat(`\`, slashes))
		}
		slashes = 0
		b.WriteByte(c)
	}
	b.WriteString(strings.Repeat(`\`, slashes*2)) // 结尾的反斜杠挨着收尾引号：加倍
	b.WriteByte('"')
	return b.String()
}
