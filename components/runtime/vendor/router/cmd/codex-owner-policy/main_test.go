package main

import "testing"

func TestRunRejectsInvalidRequests(t *testing.T) {
	for _, args := range [][]string{
		nil,
		{"--action", "unknown", "--persona", "test-beta"},
		{"--action", "check", "--persona", "../escape"},
		{"--action", "check", "--persona", "test-beta", "extra"},
		{"--action", "install", "--persona", "test-beta"},
		{"--action", "check", "--persona", "test-beta", "--release-approval", "/tmp/approval"},
	} {
		if run(args) == nil {
			t.Fatalf("accepted invalid request: %#v", args)
		}
	}
}
