package toolchain

import (
	"crypto/sha256"
	"encoding/hex"
	"path/filepath"
	"strings"
)

// FilesystemRule is one immutable host toolchain rule in persona-standard.
// Owner-managed task roots are rendered separately by ownerpolicy.
type FilesystemRule struct {
	Path   string
	Access string
}

// FilesystemRules returns the installed developer-toolchain capability domain,
// not a list of individual commands. The broad roots cover their binaries,
// libraries, SDKs, package data, shims, and interpreter standard libraries.
func FilesystemRules(home string) []FilesystemRule {
	localBin := filepath.Join(home, ".local", "bin")
	return []FilesystemRule{
		{Path: "/opt/homebrew", Access: "read"},
		{Path: "/usr/local", Access: "read"},
		{Path: "/Library/Developer/CommandLineTools", Access: "read"},
		{Path: "/Library/Frameworks", Access: "read"},
		{Path: "/Library/Java/JavaVirtualMachines", Access: "read"},
		{Path: filepath.Join(home, ".pyenv"), Access: "read"},
		{Path: filepath.Join(home, ".bun"), Access: "read"},
		{Path: localBin, Access: "read"},
		{Path: filepath.Join(home, ".local", "share", "uv"), Access: "read"},
		// These launchers are runtime-control or retired-harness artifacts, not
		// developer tools. Narrow denies override the readable bin directory.
		{Path: filepath.Join(localBin, "codex"), Access: "deny"},
		{Path: filepath.Join(localBin, "codex-code-mode-host"), Access: "deny"},
		{Path: filepath.Join(localBin, "openclaw.bak"), Access: "deny"},
	}
}

// Environment is the scrubbed app-server environment inherited by spawned
// commands. Volatile caches live below a persona-separated /tmp root so tools
// do not require broad writes in the owner's home and macOS can reclaim them.
func Environment(home, codexHome string) []string {
	digest := sha256.Sum256([]byte(codexHome))
	cache := filepath.Join("/tmp", "codex-tool-cache-"+hex.EncodeToString(digest[:8]))
	developerDir := "/Library/Developer/CommandLineTools"
	path := strings.Join([]string{
		filepath.Join(home, ".pyenv", "shims"),
		filepath.Join(home, ".bun", "bin"),
		filepath.Join(home, ".local", "bin"),
		"/opt/homebrew/bin",
		"/opt/homebrew/sbin",
		"/usr/local/bin",
		filepath.Join(developerDir, "usr", "bin"),
		"/usr/bin",
		"/bin",
		"/usr/sbin",
		"/sbin",
	}, ":")
	return []string{
		"HOME=" + home,
		"CODEX_HOME=" + codexHome,
		"LANG=en_US.UTF-8",
		"PATH=" + path,
		"TMPDIR=/tmp",
		"DEVELOPER_DIR=" + developerDir,
		"SDKROOT=" + filepath.Join(developerDir, "SDKs", "MacOSX.sdk"),
		"PYENV_ROOT=" + filepath.Join(home, ".pyenv"),
		"BUN_INSTALL=" + filepath.Join(home, ".bun"),
		"XDG_CACHE_HOME=" + filepath.Join(cache, "xdg-cache"),
		"XDG_CONFIG_HOME=" + filepath.Join(cache, "xdg-config"),
		"XDG_DATA_HOME=" + filepath.Join(cache, "xdg-data"),
		"PIP_CACHE_DIR=" + filepath.Join(cache, "pip"),
		"UV_CACHE_DIR=" + filepath.Join(cache, "uv"),
		"npm_config_cache=" + filepath.Join(cache, "npm"),
		"BUN_INSTALL_CACHE_DIR=" + filepath.Join(cache, "bun"),
		"GOCACHE=" + filepath.Join(cache, "go-build"),
		"GOMODCACHE=" + filepath.Join(cache, "go-mod"),
		"GOPATH=" + filepath.Join(cache, "gopath"),
		"MPLCONFIGDIR=" + filepath.Join(cache, "matplotlib"),
		"IPYTHONDIR=" + filepath.Join(cache, "ipython"),
		"JUPYTER_RUNTIME_DIR=" + filepath.Join(cache, "jupyter-runtime"),
	}
}
