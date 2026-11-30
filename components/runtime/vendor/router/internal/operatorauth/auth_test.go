package operatorauth

import "testing"

func TestManualOperatorBoundaryRequiresExplicitSameUIDMode(t *testing.T) {
	if err := validatePrincipal(BoundarySameUIDManualOwner, 501, 501, 501); err != nil {
		t.Fatal(err)
	}
	if err := validatePrincipal("", 501, 501, 501); err == nil {
		t.Fatal("implicit same-UID boundary accepted")
	}
	if err := validatePrincipal("distinct_uid", 501, 501, 501); err == nil {
		t.Fatal("unknown boundary accepted")
	}
	if err := validatePrincipal(BoundarySameUIDManualOwner, 502, 501, 502); err == nil {
		t.Fatal("different operator UID accepted in same-UID mode")
	}
	if err := validatePrincipal(BoundarySameUIDManualOwner, 501, 501, 502); err == nil {
		t.Fatal("wrong effective UID used operator approval")
	}
}
