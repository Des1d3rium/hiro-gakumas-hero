package settings

import (
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// 开局页标题旁的设备下拉：点得开、选了就保存，之后的任务用新设备（12-27 用户：点不了）。
func TestDeviceControlOpensAndSaves(t *testing.T) {
	h := plugintest.New(map[string]string{"device list": deviceInventoryJSON, "device select": `{"current":{"backend":"scrcpy","serial":"PHONE"}}`})
	s := New((&fake{}).deps())
	tt := ui.NewTester(func(c *ui.Context) { s.DeviceControl(c, h) }, 700, 400)
	tt.Frame()
	tt.Frame()
	if err := tt.Click(s.DeviceName()); err != nil {
		t.Fatalf("%v %q", err, tt.Texts())
	}
	tt.Frame()
	want := ""
	for _, it := range tt.Menu() {
		if strings.Contains(it, "PHONE") {
			want = it
		}
	}
	if want == "" {
		t.Fatalf("点开后没有菜单或缺设备：%q", tt.Menu())
	}
	if err := tt.ChooseMenuItem(want); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !h.Called("device select --backend scrcpy --serial PHONE") {
		t.Errorf("没保存：%q", h.Calls)
	}
	if got := s.DeviceName(); !strings.Contains(got, "PHONE") {
		t.Errorf("保存后要显示新设备：%q", got)
	}
}

// 保存新设备期间算「正在切换」（开局页据此锁住「开始」），存完、失败都要放开；检测连接时写明为什么点不了。
func TestDeviceSwitchingWhileSaving(t *testing.T) {
	h := plugintest.New(map[string]string{"device list": deviceInventoryJSON})
	s := New((&fake{}).deps())
	tt := ui.NewTester(func(c *ui.Context) { s.DeviceControl(c, h) }, 700, 400)
	tt.Frame()
	h.Hold = true
	s.devices.draft = deviceTarget{Backend: "mumu"}
	s.saveDevice(h)
	tt.Frame()
	if !s.DeviceSwitching() || !tt.HasText("正在切换…") {
		t.Errorf("保存中：%q", tt.Texts())
	}
	h.Release() // 没有桩结果 = 失败
	if s.DeviceSwitching() {
		t.Error("失败也要放开")
	}
	s.devices.err, s.probing = "", true
	tt.Frame()
	if !tt.HasText("正在检测游戏连接，完成后可切换设备") {
		t.Errorf("%q", tt.Texts())
	}
}
