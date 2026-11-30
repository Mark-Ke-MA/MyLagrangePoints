package ownerpolicy

import (
	"bytes"
	"codex-persona-router/internal/securefs"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

const (
	WritableBeginMarker = "# BEGIN OWNER-MANAGED EXTRA WRITABLE ROOTS"
	WritableEndMarker   = "# END OWNER-MANAGED EXTRA WRITABLE ROOTS"
	ReadableBeginMarker = "# BEGIN OWNER-MANAGED EXTRA READABLE ROOTS"
	ReadableEndMarker   = "# END OWNER-MANAGED EXTRA READABLE ROOTS"
	maxRootsPerAccess   = 32
	maxLine             = 4096
)

type Policy struct {
	Writable []string
	Readable []string
}

type Change struct {
	Path   string
	Access string
	Added  bool
}

type accessMode uint8

const (
	writableAccess accessMode = iota
	readableAccess
)

// Load reads a private, owner-maintained list containing one absolute
// directory per line. Empty lines and comments beginning with # are ignored.
func Load(path, home, policyRoot string) ([]string, error) {
	return load(path, home, policyRoot, writableAccess, false)
}

func load(path, home, policyRoot string, access accessMode, allowMissing bool) ([]string, error) {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return nil, fmt.Errorf("owner policy rejected")
	}
	defer securefs.Zero(raw)
	return parse(raw, home, policyRoot, access, allowMissing)
}

func LoadPolicy(writablePath, readablePath, home, policyRoot string) (Policy, error) {
	return loadPolicy(writablePath, readablePath, home, policyRoot, false)
}

func loadPolicy(writablePath, readablePath, home, policyRoot string, allowMissing bool) (Policy, error) {
	writable, err := load(writablePath, home, policyRoot, writableAccess, allowMissing)
	if err != nil {
		return Policy{}, err
	}
	readable, err := load(readablePath, home, policyRoot, readableAccess, allowMissing)
	if err != nil {
		return Policy{}, err
	}
	if err := validateAccessSeparation(writable, readable); err != nil {
		return Policy{}, err
	}
	return Policy{Writable: writable, Readable: readable}, nil
}

func Parse(raw []byte, home, policyRoot string) ([]string, error) {
	return parse(raw, home, policyRoot, writableAccess, false)
}

// ParseReadable validates an owner-selected read-only root list. Unlike
// writable roots, readable roots may be outside the owner's home so reviewed
// system capability directories can be exposed without granting writes.
func ParseReadable(raw []byte, home, policyRoot string) ([]string, error) {
	return parse(raw, home, policyRoot, readableAccess, false)
}

func parse(raw []byte, home, policyRoot string, access accessMode, allowMissing bool) ([]string, error) {
	if !filepath.IsAbs(home) || filepath.Clean(home) != home ||
		!filepath.IsAbs(policyRoot) || filepath.Clean(policyRoot) != policyRoot ||
		(access != writableAccess && access != readableAccess) {
		return nil, fmt.Errorf("owner policy rejected")
	}
	seen := map[string]bool{}
	var roots []string
	for _, rawLine := range strings.Split(string(raw), "\n") {
		line := strings.TrimSpace(rawLine)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if len(line) > maxLine || !filepath.IsAbs(line) || filepath.Clean(line) != line {
			return nil, fmt.Errorf("owner policy rejected")
		}
		if line == home || (access == writableAccess && !isWithin(line, home)) ||
			overlaps(line, policyRoot) {
			return nil, fmt.Errorf("owner policy rejected")
		}
		info, err := os.Lstat(line)
		if err != nil && !(allowMissing && errors.Is(err, os.ErrNotExist)) {
			return nil, fmt.Errorf("owner policy rejected")
		}
		if err == nil && (!info.IsDir() || info.Mode()&os.ModeSymlink != 0) {
			return nil, fmt.Errorf("owner policy rejected")
		}
		if securefs.CheckNoSymlinkAncestors(filepath.Dir(line)) != nil {
			return nil, fmt.Errorf("owner policy rejected")
		}
		if seen[line] || len(roots) == maxRootsPerAccess {
			return nil, fmt.Errorf("owner policy rejected")
		}
		seen[line] = true
		roots = append(roots, line)
	}
	sort.Strings(roots)
	return roots, nil
}

func validateAccessSeparation(writable, readable []string) error {
	writableSet := make(map[string]bool, len(writable))
	for _, path := range writable {
		writableSet[path] = true
	}
	for _, path := range readable {
		if writableSet[path] {
			return fmt.Errorf("owner policy access overlap rejected")
		}
	}
	return nil
}

func renderSection(base []byte, beginMarker, endMarker string, roots []string, suffix string) ([]byte, error) {
	begin := bytes.Count(base, []byte(beginMarker))
	end := bytes.Count(base, []byte(endMarker))
	if begin != 1 || end != 1 {
		return nil, fmt.Errorf("owner policy markers rejected")
	}
	beginAt := bytes.Index(base, []byte(beginMarker))
	endAt := bytes.Index(base, []byte(endMarker))
	if beginAt < 0 || endAt <= beginAt {
		return nil, fmt.Errorf("owner policy markers rejected")
	}
	beginLineEnd := bytes.IndexByte(base[beginAt:], '\n')
	if beginLineEnd < 0 {
		return nil, fmt.Errorf("owner policy markers rejected")
	}
	insertAt := beginAt + beginLineEnd + 1
	var rendered bytes.Buffer
	rendered.Write(base[:insertAt])
	for _, root := range roots {
		quoted, err := json.Marshal(root)
		if err != nil {
			return nil, fmt.Errorf("owner policy rejected")
		}
		rendered.Write(quoted)
		rendered.WriteString(suffix)
	}
	rendered.Write(base[endAt:])
	return rendered.Bytes(), nil
}

func Render(base []byte, policy Policy) ([]byte, error) {
	if err := validateAccessSeparation(policy.Writable, policy.Readable); err != nil {
		return nil, err
	}
	rendered, err := renderSection(
		base, WritableBeginMarker, WritableEndMarker, policy.Writable, " = true\n",
	)
	if err != nil {
		return nil, err
	}
	return renderSection(
		rendered, ReadableBeginMarker, ReadableEndMarker, policy.Readable, " = \"read\"\n",
	)
}

func RenderFiles(basePath, writableAppliedPath, readableAppliedPath, home, policyRoot string) ([]byte, error) {
	base, err := securefs.LoadPrivate(basePath)
	if err != nil {
		return nil, fmt.Errorf("base Codex config rejected")
	}
	defer securefs.Zero(base)
	policy, err := LoadPolicy(writableAppliedPath, readableAppliedPath, home, policyRoot)
	if err != nil {
		return nil, err
	}
	return Render(base, policy)
}

func Apply(writableDraftPath, writableAppliedPath, readableDraftPath, readableAppliedPath, home, policyRoot string) error {
	policy, err := LoadPolicy(writableDraftPath, readableDraftPath, home, policyRoot)
	if err != nil {
		return fmt.Errorf("owner policy draft rejected")
	}
	writableRaw, err := securefs.LoadPrivate(writableDraftPath)
	if err != nil {
		return fmt.Errorf("owner policy draft rejected")
	}
	defer securefs.Zero(writableRaw)
	readableRaw, err := securefs.LoadPrivate(readableDraftPath)
	if err != nil {
		return fmt.Errorf("owner policy draft rejected")
	}
	defer securefs.Zero(readableRaw)
	if len(policy.Writable) > maxRootsPerAccess || len(policy.Readable) > maxRootsPerAccess {
		return fmt.Errorf("owner policy draft rejected")
	}
	if err := securefs.AtomicPrivateWrite(writableAppliedPath, writableRaw); err != nil {
		return fmt.Errorf("owner policy apply failed")
	}
	if err := securefs.AtomicPrivateWrite(readableAppliedPath, readableRaw); err != nil {
		return fmt.Errorf("owner policy apply failed")
	}
	return nil
}

func Diff(writableDraftPath, writableAppliedPath, readableDraftPath, readableAppliedPath, home, policyRoot string) ([]Change, error) {
	draft, err := LoadPolicy(writableDraftPath, readableDraftPath, home, policyRoot)
	if err != nil {
		return nil, fmt.Errorf("owner policy draft rejected")
	}
	applied, err := loadPolicy(writableAppliedPath, readableAppliedPath, home, policyRoot, true)
	if err != nil {
		return nil, fmt.Errorf("owner policy applied snapshot rejected")
	}
	var changes []Change
	changes = append(changes, diffAccess(draft.Writable, applied.Writable, "write")...)
	changes = append(changes, diffAccess(draft.Readable, applied.Readable, "read")...)
	sort.Slice(changes, func(i, j int) bool {
		if changes[i].Access != changes[j].Access {
			return changes[i].Access < changes[j].Access
		}
		if changes[i].Path != changes[j].Path {
			return changes[i].Path < changes[j].Path
		}
		return !changes[i].Added && changes[j].Added
	})
	return changes, nil
}

func diffAccess(draft, applied []string, access string) []Change {
	draftSet := make(map[string]bool, len(draft))
	appliedSet := make(map[string]bool, len(applied))
	for _, path := range draft {
		draftSet[path] = true
	}
	for _, path := range applied {
		appliedSet[path] = true
	}
	var changes []Change
	for _, path := range applied {
		if !draftSet[path] {
			changes = append(changes, Change{Path: path, Access: access})
		}
	}
	for _, path := range draft {
		if !appliedSet[path] {
			changes = append(changes, Change{Path: path, Access: access, Added: true})
		}
	}
	return changes
}

func isWithin(path, parent string) bool {
	rel, err := filepath.Rel(parent, path)
	return err == nil && rel != "." && rel != ".." &&
		!strings.HasPrefix(rel, ".."+string(filepath.Separator))
}

func overlaps(a, b string) bool {
	return a == b || isWithin(a, b) || isWithin(b, a)
}
