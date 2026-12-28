package settings

import (
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// 开局页标题旁的设备下拉：和「设置 → 游戏与账号 → 设备」改的是同一份全局设置（device select），任务运行时不能换。

type deviceOption struct {
	label  string
	target deviceTarget
}

// deviceOptions 是不用再填序列号就能直接换的：自动、本机的模拟器 / DMM / PlayCover、已连接的 Android 设备。
func (s *S) deviceOptions() []deviceOption {
	d := s.devices.data
	if d == nil {
		return nil
	}
	var out []deviceOption
	for _, b := range d.Backends {
		if b.Available && (b.ID == "mumu" || b.ID == "leidian" || !androidBackend(b.ID)) {
			out = append(out, deviceOption{b.Name, deviceTarget{Backend: b.ID, Automatic: b.ID == "auto"}})
		}
	}
	for _, x := range d.Devices {
		if x.State != "device" {
			continue
		}
		backend := x.Backend
		if backend == "" {
			backend = "scrcpy"
		}
		out = append(out, deviceOption{strings.TrimSpace(x.Name + " · " + x.Serial), deviceTarget{Backend: backend, Serial: x.Serial}})
	}
	return out
}

func (s *S) currentDevice() deviceTarget {
	cur := s.devices.data.Current
	if cur.Automatic || cur.Backend == "" || cur.Backend == "auto" {
		return deviceTarget{Backend: "auto", Automatic: true}
	}
	return deviceTarget{Backend: cur.Backend, Serial: cur.Serial}
}

// DeviceName 是现在用的设备；还没读到时为空。
func (s *S) DeviceName() string {
	if s.devices.data == nil {
		return ""
	}
	cur := s.currentDevice()
	for _, o := range s.deviceOptions() {
		if o.target == cur {
			return o.label
		}
	}
	for _, b := range s.devices.data.Backends {
		if b.ID == cur.Backend {
			return strings.TrimSpace(b.Name + " " + cur.Serial)
		}
	}
	if cur.Automatic {
		return "自动选择"
	}
	return strings.TrimSpace(cur.Backend + " " + cur.Serial)
}

// DeviceSwitching 是正在保存新选的设备。
func (s *S) DeviceSwitching() bool { return s.devices.saving }

// DeviceControl 画设备下拉。
func (s *S) DeviceControl(c *ui.Context, h plugin.Host) {
	p := &s.devices
	if p.data == nil && !p.busy && p.err == "" && h.LiveJob() == "" { // 任务运行中本来就不能换，不去搜索设备
		s.searchDevices(h)
	}
	ui.Row(c).Key("device-control").Gap(kit.S3).AlignItems(ui.Center).Wrap().Children(func() {
		running := h.LiveJob() != "" || h.Pending()
		note := "全局设置，更改后对所有任务生效"
		switch {
		case p.err != "":
			ui.Text(c, "设备操作失败："+p.err).FontSize(kit.FNote).TextColor(kit.BadInk).MaxLines(1).Ellipsis("…").Shrink(1).Tooltip(p.err)
			note = ""
		case running:
			note = "任务运行期间无法切换设备"
		case s.probing: // 开助手时会检测，要几秒到几十秒：写明为什么点不了
			note = "正在检测游戏连接，完成后可切换设备"
		}
		if note != "" {
			ui.Text(c, note).FontSize(kit.FNote).TextColor(kit.Ink3)
		}
		ui.Text(c, "设备").FontSize(kit.FSmall).TextColor(kit.Ink2)
		name := s.DeviceName()
		switch {
		case p.saving:
			name = "正在切换…"
		case p.busy:
			name = "正在读取…"
		case name == "":
			name = "未读取"
		}
		c.Key("device-menu") // 要在建按钮之前给：菜单按建时的身份记，之后再改 Key 点了就没有菜单
		ui.PopoverMenuButton(c, name, func(m *ui.Menu) {
			for _, o := range s.deviceOptions() {
				on := o.target == s.currentDevice()
				if m.Item(o.label).Radio(on).Chosen() && !on && !running {
					p.draft = o.target
					s.saveDevice(h)
				}
			}
			if len(s.deviceOptions()) > 0 {
				m.Separator()
			}
			if m.Item("重新搜索").Chosen() {
				s.searchDevices(h)
			}
			if m.Item("设备设置…").Chosen() {
				h.OpenPanel("settings", "game")
			}
		}).Label("设备："+name).Disabled(p.busy || running || s.probing || p.prompt.Busy).
			FontSize(kit.FSmall).TextColor(kit.Ink).Padding(kit.S2, kit.S4).Radius(kit.R8).Background(kit.CardBg).Border(kit.Hair, kit.LineStr)
	})
}
