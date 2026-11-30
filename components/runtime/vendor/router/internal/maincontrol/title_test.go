package maincontrol

import "testing"

const testProtectedMainTitle = "主会话 - 测试"

func TestValidProtectedMainTitle(t *testing.T) {
	valid := []string{testProtectedMainTitle, "主会话 - TESTER", "main"}
	for _, value := range valid {
		if !ValidProtectedMainTitle(value) {
			t.Fatalf("valid protected main title rejected: %q", value)
		}
	}
	invalid := []string{"", " 主会话 - 测试", "主会话 - 测试 ", "主会话\n- 测试"}
	for _, value := range invalid {
		if ValidProtectedMainTitle(value) {
			t.Fatalf("invalid protected main title accepted: %q", value)
		}
	}
	tooLong := ""
	for i := 0; i < maxProtectedMainTitleRunes+1; i++ {
		tooLong += "界"
	}
	if ValidProtectedMainTitle(tooLong) {
		t.Fatal("oversized protected main title accepted")
	}
}

func TestOperatorAndGuardianRejectMissingProtectedMainTitle(t *testing.T) {
	op := &Operator{}
	if err := op.ensureMainName(t.Context(), "thread"); err == nil {
		t.Fatal("operator accepted missing protected main title")
	}
	g := &Guardian{}
	if ValidProtectedMainTitle(g.ProtectedMainTitle) {
		t.Fatal("guardian default title unexpectedly valid")
	}
}
