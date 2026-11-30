package codexapp

import "testing"

func TestThreadProjectParsingAndUnassignedCreation(t *testing.T) {
	for _, raw := range []string{`{"thread":{"id":"t","projectId":null}}`, `{"thread":{"id":"t","projectId":"cabinet"}}`} {
		thread, err := parseThreadSummary([]byte(raw))
		if err != nil {
			t.Fatal(err)
		}
		if raw == `{"thread":{"id":"t","projectId":null}}` {
			if thread.ProjectID != "" {
				t.Fatal("null project parsed as assigned")
			}
		} else if thread.ProjectID != "cabinet" {
			t.Fatal("canonical project not parsed")
		}
	}
	if _, ok := freshThreadParams(Config{}, "")["projectId"]; ok {
		t.Fatal("unassigned thread acquired project")
	}
}
