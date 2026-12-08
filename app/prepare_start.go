package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"time"
)

// 算法预检最多 60 秒，额外留出读取编成和生成待确认记录的时间。
var prepareStartClient = &http.Client{Timeout: 75 * time.Second}

func prepareStartViaService(ctx context.Context, args []string) (Result, bool) {
	if len(args) < 2 || args[0] != "run" || args[1] != "start" ||
		os.Getenv("HIRO_CLI") != "" || os.Getenv("HIRO_AGENT_SANDBOX") != "" {
		return Result{}, false
	}
	req := serviceRequest(ctx, "run/prepare-start", map[string]any{"args": args[2:]})
	if req == nil {
		return Result{}, false
	}
	resp, err := prepareStartClient.Do(req)
	if err != nil {
		return prepareStartFailure(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return Result{}, false
	}
	var r Result
	if err := json.NewDecoder(resp.Body).Decode(&r); err != nil {
		return prepareStartFailure(err)
	}
	decodePending(&r)
	if r.OK && r.Pending != nil && r.Pending.ID != "" || !r.OK && r.Error != nil {
		return r, true
	}
	return Result{}, false
}

func prepareStartFailure(err error) (Result, bool) {
	if errors.Is(err, context.DeadlineExceeded) {
		// 服务可能仍在准备或已写盘，不能让 CLI 再生成一份待确认记录。
		return Result{Exit: 1, Error: &CliError{Code: "prepare_start_timeout", Message: "后台准备开局超时，请稍后重试"}}, true
	}
	return Result{}, false
}
