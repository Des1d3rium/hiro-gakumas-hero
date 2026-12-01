package main

import "testing"

func TestElevateParamsCarriesHiroHome(t *testing.T) {
	t.Setenv("HIRO_HOME", "")
	if got := elevateParams(); got != restartServiceFlag {
		t.Fatalf("没有自定义 HIRO_HOME 时只带 %s，得到 %q", restartServiceFlag, got)
	}
	t.Setenv("HIRO_HOME", `C:\Users\matto\hiro-explore\home`)
	if got, want := elevateParams(), restartServiceFlag+` --hiro-home=C:\Users\matto\hiro-explore\home`; got != want {
		t.Fatalf("got %q want %q", got, want)
	}
	t.Setenv("HIRO_HOME", `C:\Users\Some One\hiro home\`)
	if got, want := elevateParams(), restartServiceFlag+` "--hiro-home=C:\Users\Some One\hiro home\\"`; got != want {
		t.Fatalf("路径带空格要整体加引号、结尾反斜杠加倍：got %q want %q", got, want)
	}
}

func TestWindowsQuote(t *testing.T) {
	for in, want := range map[string]string{
		``:          `""`,
		`abc`:       `abc`,
		`a b`:       `"a b"`,
		`a"b`:       `"a\"b"`,
		`a\b c`:     `"a\b c"`,
		`a\\"b c`:   `"a\\\\\"b c"`,
		`C:\x y\`:   `"C:\x y\\"`,
		`no\space\`: `no\space\`,
	} {
		if got := windowsQuote(in); got != want {
			t.Errorf("windowsQuote(%q) = %q, want %q", in, got, want)
		}
	}
}
