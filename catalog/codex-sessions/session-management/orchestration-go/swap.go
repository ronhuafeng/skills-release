package sessionmanagement

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

// swapAsideNames are the entries of a Codex home that describe the sessions
// being replaced. They move aside together; Codex rebuilds its databases from
// the new session tree.
// swapCarriedAsideNames are moved aside when prepared databases replace them;
// the name index stays, because the carried database keeps every name.
var swapCarriedAsideNames = []string{
	"sessions", "archived_sessions",
	"state_5.sqlite", "state_5.sqlite-shm", "state_5.sqlite-wal",
	"thread_history_1.sqlite", "thread_history_1.sqlite-shm", "thread_history_1.sqlite-wal",
	".codex-global-state.sqlite", ".codex-global-state.sqlite-shm", ".codex-global-state.sqlite-wal",
	"goals_1.sqlite", "goals_1.sqlite-shm", "goals_1.sqlite-wal",
	"queue_1.sqlite", "queue_1.sqlite-shm", "queue_1.sqlite-wal",
	"sqlite/codex.db", "sqlite/codex.db-shm", "sqlite/codex.db-wal",
}

var swapAsideNames = []string{
	"sessions", "archived_sessions", "session_index.jsonl",
	"state_5.sqlite", "state_5.sqlite-shm", "state_5.sqlite-wal",
	"thread_history_1.sqlite", "thread_history_1.sqlite-shm", "thread_history_1.sqlite-wal",
}

// SwapMove is one rename the swap performs, in order.
type SwapMove struct {
	From string `json:"from"`
	To   string `json:"to"`
	Done bool   `json:"done"`
}

// SwapReceipt is the only record of a swap. It is written before the first
// move and after every move.
type SwapReceipt struct {
	Status     string     `json:"status"`
	CodexHome  string     `json:"codex_home"`
	StagedHome string     `json:"staged_home"`
	StateDir   string     `json:"state_dir,omitempty"`
	AsideDir   string     `json:"aside_dir"`
	Check      StageCheck `json:"check"`
	Moves      []SwapMove `json:"moves"`
	Error      string     `json:"error,omitempty"`
}

// codexProcessPattern matches every process that can write a Codex home: the
// standalone Codex app, the Codex desktop helpers bundled inside the ChatGPT
// app, the ChatGPT app itself, and any app-server.
const codexProcessPattern = "Codex.app/Contents/MacOS|Codex Framework.framework|ChatGPT.app/Contents/MacOS|codex app-server"

// codexRunning reports a running Codex app or app-server. A swap under a
// running Codex would race its writers.
var codexRunning = func() (bool, error) {
	output, err := exec.Command("pgrep", "-fl", codexProcessPattern).Output()
	var exit *exec.ExitError
	if errors.As(err, &exit) && exit.ExitCode() == 1 {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	return strings.TrimSpace(string(output)) != "", nil
}

// SwapStore replaces a home's session tree with a checked staged tree. It
// runs the stage check immediately before the first move and refuses on any
// problem or while Codex runs. The replaced entries move into a new
// directory inside the home and are never deleted. The receipt must not exist;
// a swap is performed at most once and never repeated after an error.
//
// With a state dir prepared by CarryState, the live state databases move aside
// and the prepared ones move in, so Codex keeps every row the carry kept.
// Without it, the databases and name index move aside and Codex rebuilds them,
// which loses names, sections, projects, and links.
func SwapStore(codexHome string, stagedHome string, receiptPath string, stateDir string) (SwapReceipt, error) {
	receipt := SwapReceipt{Status: "refused", CodexHome: codexHome, StagedHome: stagedHome, StateDir: stateDir}
	if !absoluteCleanPath(codexHome) || !absoluteCleanPath(stagedHome) || !absoluteCleanPath(receiptPath) ||
		(stateDir != "" && !absoluteCleanPath(stateDir)) {
		return receipt, fmt.Errorf("codex home, staged home, state dir, and receipt must be absolute clean paths")
	}
	if pathInside(codexHome, receiptPath) || pathInside(stagedHome, receiptPath) {
		return receipt, fmt.Errorf("the receipt must lie outside both homes")
	}
	if _, err := os.Lstat(receiptPath); err == nil || !os.IsNotExist(err) {
		return receipt, fmt.Errorf("a receipt already exists at %s; a swap is never repeated", receiptPath)
	}
	running, err := codexRunning()
	if err != nil {
		return receipt, fmt.Errorf("cannot tell whether Codex is running: %w", err)
	}
	if running {
		return receipt, fmt.Errorf("Codex is running; quit the app and every app-server first")
	}
	check, err := CheckStage(codexHome, stagedHome)
	receipt.Check = check
	if err != nil {
		return receipt, fmt.Errorf("stage check: %w", err)
	}
	if len(check.Problems) > 0 {
		return receipt, fmt.Errorf("stage check found %d problems; restage before swapping", len(check.Problems))
	}

	receipt.AsideDir = filepath.Join(codexHome, "session-swap-"+time.Now().UTC().Format("20060102T150405Z"))
	asideNames := swapAsideNames
	if stateDir != "" {
		asideNames = swapCarriedAsideNames
		for _, name := range carryDatabases {
			if fileExists(filepath.Join(stateDir, name)) != fileExists(filepath.Join(codexHome, name)) {
				return receipt, fmt.Errorf("state dir and codex home disagree on %s", name)
			}
		}
	}
	for _, name := range asideNames {
		from := filepath.Join(codexHome, name)
		if _, err := os.Lstat(from); err == nil {
			receipt.Moves = append(receipt.Moves, SwapMove{From: from, To: filepath.Join(receipt.AsideDir, name)})
		} else if !os.IsNotExist(err) {
			return receipt, err
		}
	}
	incoming := map[string]string{"sessions": stagedHome, "archived_sessions": stagedHome}
	order := []string{"sessions", "archived_sessions"}
	if stateDir != "" {
		for _, name := range carryDatabases {
			if fileExists(filepath.Join(stateDir, name)) {
				incoming[name] = stateDir
				order = append(order, name)
			}
		}
	}
	for _, name := range order {
		from := filepath.Join(incoming[name], name)
		if _, err := os.Lstat(from); err == nil {
			receipt.Moves = append(receipt.Moves, SwapMove{From: from, To: filepath.Join(codexHome, name)})
		} else if !os.IsNotExist(err) {
			return receipt, err
		}
	}
	// The check takes minutes; Codex may have started meanwhile.
	if running, err := codexRunning(); err != nil || running {
		return receipt, fmt.Errorf("Codex started during the stage check (running=%v, error=%v); nothing was moved", running, err)
	}
	receipt.Status = "started"
	if err := writeSwapReceipt(receiptPath, receipt, true); err != nil {
		return receipt, err
	}
	if err := os.Mkdir(receipt.AsideDir, 0o700); err != nil {
		return receipt, failSwap(receiptPath, &receipt, err)
	}
	for index := range receipt.Moves {
		move := &receipt.Moves[index]
		if _, err := os.Lstat(move.To); err == nil || !os.IsNotExist(err) {
			return receipt, failSwap(receiptPath, &receipt, fmt.Errorf("swap target already exists: %s", move.To))
		}
		if err := os.MkdirAll(filepath.Dir(move.To), 0o700); err != nil {
			return receipt, failSwap(receiptPath, &receipt, err)
		}
		if err := os.Rename(move.From, move.To); err != nil {
			return receipt, failSwap(receiptPath, &receipt, err)
		}
		move.Done = true
		if err := writeSwapReceipt(receiptPath, receipt, false); err != nil {
			return receipt, err
		}
	}
	receipt.Status = "swapped"
	return receipt, writeSwapReceipt(receiptPath, receipt, false)
}

func failSwap(receiptPath string, receipt *SwapReceipt, cause error) error {
	receipt.Status = "partial"
	receipt.Error = cause.Error()
	return errors.Join(cause, writeSwapReceipt(receiptPath, *receipt, false))
}

func writeSwapReceipt(path string, receipt SwapReceipt, create bool) error {
	encoded, err := json.MarshalIndent(receipt, "", "  ")
	if err != nil {
		return err
	}
	encoded = append(encoded, '\n')
	if create {
		file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
		if err != nil {
			return err
		}
		_, err = file.Write(encoded)
		return errors.Join(err, file.Close())
	}
	temporary := path + ".writing"
	if err := os.WriteFile(temporary, encoded, 0o600); err != nil {
		return err
	}
	return os.Rename(temporary, path)
}
