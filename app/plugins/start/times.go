package start

import (
	"strconv"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// 开局页「连跑 N 局」（12-23 用户）：开局带 --times N，每局正常打完服务接着开下一局（jobs.repeat_params）。
// 每局都不写编成：初 / N.I.A / H.I.F 选拔要勾「用游戏里现成的编成」并选好号；H.I.F 本战不走编成，直接能连跑。
// 按模式记（H.I.F 选拔、本战分开）在 HIRO_HOME/start-prefs.json。

const timesMax = 20

func (s *state) timesShown() bool {
	id := modes[s.mode].id
	return !s.resume && s.pick.Chosen.ID != "" && (id == "hajime" || id == "nia" || id == "hif")
}

func (s *state) timesKey() string {
	if id := modes[s.mode].id; id == "hif" {
		return id + "/" + []string{"qualify", "main"}[s.hifMain]
	}
	return modes[s.mode].id
}

// timesOK：这一局每次开都不写编成（H.I.F 本战；或勾了现成编成、两个号都选了）。
func (s *state) timesOK() bool {
	if modes[s.mode].id == "hif" && s.hifMain == 1 {
		return true
	}
	a, ok := s.formSetArgs()
	return ok && len(a) > 0
}

// timesArgs 是 --times N：1 局不带；要连跑但每局要写编成时 ok=false（不发起）。
func (s *state) timesArgs() (args []string, ok bool) {
	if !s.timesShown() {
		return nil, true
	}
	n := s.search.times[s.timesKey()]
	if n < 2 {
		return nil, true
	}
	if !s.timesOK() {
		return nil, false
	}
	return []string{"--times", strconv.Itoa(n)}, true
}

func (s *state) drawTimes(c *ui.Context, h plugin.Host) {
	s.search.load(h)
	key := s.timesKey()
	n := min(max(s.search.times[key], 1), timesMax)
	opts := make([]string, timesMax)
	for i := range opts {
		opts[i] = strconv.Itoa(i+1) + " 局"
	}
	pick := opts[n-1]
	ui.Row(c).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
		ui.Text(c, "连跑").FontSize(kit.FSmall).TextColor(kit.Ink2)
		c.Key("times")
		ui.Select(c, &pick, opts).Label("连跑局数")
	}).Tooltip("每局正常打完接着开下一局；停机、出错或手动停止就不再开。H.I.F 选拔勾了「打完接着打本战」时，一局 = 选拔 + 本战。")
	if v, err := strconv.Atoi(strings.TrimSuffix(pick, " 局")); err == nil && v != n {
		s.search.setTimes(key, v)
		n = v
	}
	if n > 1 && !s.timesOK() {
		kit.Note(c, "连跑每局不写编成：勾上「用游戏里现成的编成」并选好编成号。")
	}
}

func (ss *searchState) setTimes(key string, n int) {
	if ss.times == nil {
		ss.times = map[string]int{}
	}
	ss.times[key] = n
	ss.save()
}

// timesRow 是确认卡上「连跑」那一行。
func timesRow(flags map[string]string) ([2]string, bool) {
	if n, _ := strconv.Atoi(flags["times"]); n > 1 {
		return [2]string{"连跑", "共 " + flags["times"] + " 局：每局正常打完接着开下一局，停机、出错或手动停止就不再开"}, true
	}
	return [2]string{}, false
}
