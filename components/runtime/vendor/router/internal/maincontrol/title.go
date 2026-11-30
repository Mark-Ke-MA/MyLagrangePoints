package maincontrol

import (
	"strings"
	"unicode"
	"unicode/utf8"
)

const maxProtectedMainTitleRunes = 64

// ValidProtectedMainTitle accepts a short, human-readable title while
// rejecting invisible formatting that could make protected-main presentation
// ambiguous in the GUI.
func ValidProtectedMainTitle(value string) bool {
	if value == "" || !utf8.ValidString(value) || strings.TrimSpace(value) != value ||
		utf8.RuneCountInString(value) > maxProtectedMainTitleRunes {
		return false
	}
	for _, r := range value {
		if unicode.IsControl(r) {
			return false
		}
	}
	return true
}
