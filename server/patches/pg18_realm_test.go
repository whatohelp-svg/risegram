package postgres

import (
	"context"
	"crypto/sha256"
	"testing"
)

func TestFlyGramLedgerGuard(t *testing.T) {
	for _, name := range []string{"URL", "ENDPOINT_SHA256", "REALM_SHA256", "CA"} {
		t.Setenv("FLYGRAM_AIVEN_"+name, "")
	}
	ctx := context.Background()
	dsn, done, err := FlyGramLedger(ctx, "legacy", 16, 50)
	defer done()
	if err != nil || dsn != "legacy" {
		t.Fatal("legacy boot changed")
	}
	t.Setenv("FLYGRAM_CLEAN_RELAUNCH_BOOT", "1")
	t.Setenv("FLYGRAM_AIVEN_REALM_SHA256", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	t.Setenv("FLYGRAM_AIVEN_CA", "fixture")
	t.Setenv("FLYGRAM_AIVEN_URL", "postgresql://fixture:fixture@test.aivencloud.com:1234/defaultdb")
	t.Setenv("FLYGRAM_AIVEN_ENDPOINT_SHA256", "wrong")
	if got, _, e := FlyGramLedger(ctx, "legacy", 1, 3); e == nil || got != "" {
		t.Fatal("bad endpoint accepted")
	}
	if verifiedLedger.Load() != nil {
		t.Fatal("unverified ledger activated")
	}
}

func TestFlyGramAdmissionBoundToVerifiedDSN(t *testing.T) {
	original := verifiedLedger.Load()
	defer verifiedLedger.Store(original)
	digest := sha256.Sum256([]byte("verified"))
	verifiedLedger.Store(&digest)
	for _, test := range []struct {
		endpoint                 string
		max, super, other, slots int
	}{
		{"verified", 15, 3, 0, 7},
		{"wrong", 15, 3, 0, 4},
		{"verified", 15, 3, 1, 3},
		{"verified", 20, 3, 0, 9},
	} {
		c, err := calculatePostgresConnectionCapacity(test.max, test.super, test.other)
		if err != nil {
			t.Fatal(err)
		}
		applyLedgerBudget(&c, test.endpoint)
		if c.applicationSlots != test.slots || c.operatorReserved+c.applicationSlots+test.super+test.other != test.max {
			t.Fatal(c)
		}
	}
}
