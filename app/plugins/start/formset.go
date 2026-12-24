package start

import (
	"strconv"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/plan"
)

// 开局页「用游戏里现成的编成」（12-23 用户）：勾上后选支援卡、回忆各用游戏里第几号编成，开局带 --support-set / --memory-set。
// 两样都给了号，run start 就不读编成方案、不问升级支援卡、不写编成（cmd_run.py），直接用游戏里编好的那两个。
// 按「模式 / 偶像卡」记在 HIRO_HOME/start-prefs.json：换一张偶像卡不沿用别人的编成。

// formSet 是一种模式下一张偶像卡用不用现成编成、用第几号（0 = 还没选）。
type formSet struct {
	On      bool `json:"on"`
	Support int  `json:"support,omitempty"`
	Memory  int  `json:"memory,omitempty"`
}

// formSetShown：这一局能不能用现成编成：新开的初 / N.I.A / H.I.F 选拔，而且选了偶像卡（H.I.F 本战不走编成）。
func (s *state) formSetShown() bool {
	id := modes[s.mode].id
	if s.resume || s.pick.Chosen.ID == "" {
		return false
	}
	return id == "hajime" || id == "nia" || (id == "hif" && s.hifMain == 0)
}

func (s *state) formSetKey() string {
	return modes[s.mode].id + "/" + s.pick.Chosen.ID
}

// formSetArgs 是 --support-set / --memory-set：没勾为空；勾了但两个号没选全时 ok=false（不发起）。
func (s *state) formSetArgs() (args []string, ok bool) {
	if !s.formSetShown() {
		return nil, true
	}
	f := s.search.formSets[s.formSetKey()]
	if !f.On {
		return nil, true
	}
	if !validSet(f.Support) || !validSet(f.Memory) {
		return nil, false
	}
	return []string{"--support-set", strconv.Itoa(f.Support), "--memory-set", strconv.Itoa(f.Memory)}, true
}

func validSet(n int) bool { return n >= 1 && n <= plan.SetMax }

// drawFormSet 画「用游戏里现成的编成」：勾选框，勾上后两个编成号下拉框。
func (s *state) drawFormSet(c *ui.Context, h plugin.Host) {
	s.search.load(h)
	key := s.formSetKey()
	f := s.search.formSets[key]
	was := f
	ui.Row(c).Key("formset").Children(func() {
		ui.Checkbox(c, &f.On, "用游戏里现成的编成")
	}).Tooltip("开局直接选游戏里这两个编成，不按编成方案写编成，也不升级支援卡。")
	if f.On {
		ui.Row(c).Gap(kit.S4).AlignItems(ui.Center).Wrap().Children(func() {
			setSelect(c, "support", "支援卡编成", &f.Support)
			setSelect(c, "memory", "回忆编成", &f.Memory)
		})
		if !validSet(f.Support) || !validSet(f.Memory) {
			kit.Note(c, "选好支援卡、回忆各用第几号编成。")
		}
	}
	if f != was {
		s.search.setFormSet(key, f)
	}
}

// setSelect 是一个 1–20 号的下拉框；还没选号时第一项是「选编成号」。
func setSelect(c *ui.Context, kind, label string, n *int) {
	var opts []string
	if !validSet(*n) {
		opts = append(opts, setHint)
	}
	for i := 1; i <= plan.SetMax; i++ {
		opts = append(opts, strconv.Itoa(i)+" 号")
	}
	pick := setHint
	if validSet(*n) {
		pick = strconv.Itoa(*n) + " 号"
	}
	ui.Row(c).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
		ui.Text(c, label).FontSize(kit.FSmall).TextColor(kit.Ink2)
		c.Key("formset-" + kind)
		ui.Select(c, &pick, opts).Label(label + "号")
	})
	if v, err := strconv.Atoi(strings.TrimSuffix(pick, " 号")); err == nil {
		*n = v
	}
}

const setHint = "选编成号"

func (ss *searchState) setFormSet(key string, f formSet) {
	if ss.formSets == nil {
		ss.formSets = map[string]formSet{}
	}
	ss.formSets[key] = f
	ss.save()
}
