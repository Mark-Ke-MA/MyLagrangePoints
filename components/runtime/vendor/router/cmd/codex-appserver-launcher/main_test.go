package main

import "testing"

func TestLauncherCandidateAndReleaseModesAreMutuallyExclusive(t *testing.T) {
	if err := authorizeLauncherMode("", false, "", "/private/config"); err == nil {
		t.Fatal("missing launcher execution mode accepted")
	}
	if err := authorizeLauncherMode("/candidate", true, "/release", "/private/config"); err == nil {
		t.Fatal("candidate and release launcher modes combined")
	}
	if err := authorizeLauncherMode("", false, "/missing-release", "/private/config"); err == nil {
		t.Fatal("missing release authorization accepted")
	}
}
