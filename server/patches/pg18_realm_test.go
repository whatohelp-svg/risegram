package postgres

import (
	"context"

	"testing"
)

func TestFlyGramLedgerGuard(t *testing.T) {
	for _, name := range []string{"URL", "ENDPOINT_SHA256", "REALM_SHA256", "CA"} {
		t.Setenv("FLYGRAM_AIVEN_"+name, "")
	}
	ctx := context.Background()
	dsn, done, err := FlyGramLedger(ctx, "dbname=flygram_fresh", 16, 50)
	defer done()
	if err != nil || dsn != "dbname=flygram_fresh" {
		t.Fatal("legacy boot changed")
	}
	t.Setenv("FLYGRAM_CLEAN_RELAUNCH_BOOT", "1")
	t.Setenv("FLYGRAM_AIVEN_REALM_SHA256", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	t.Setenv("FLYGRAM_AIVEN_CA", "fixture")
	t.Setenv("FLYGRAM_AIVEN_URL", "postgresql://fixture:fixture@test.aivencloud.com:1234/defaultdb")
	t.Setenv("FLYGRAM_AIVEN_ENDPOINT_SHA256", "wrong")
	if got, _, e := FlyGramLedger(ctx, "dbname=flygram_fresh", 1, 3); e == nil || got != "" {
		t.Fatal("bad endpoint accepted")
	}
	if verifiedLedger.Load() != nil {
		t.Fatal("unverified ledger activated")
	}
}

func TestFlyGramCapacityAndDefaultDatabaseGuard(t *testing.T) {
	for _, name := range []string{"URL", "ENDPOINT_SHA256", "REALM_SHA256", "CA"} {
		t.Setenv("FLYGRAM_AIVEN_"+name, "")
	}
	if got, _, e := FlyGramLedger(context.Background(), "dbname=defaultdb", 1, 3); e == nil || got != "" {
		t.Fatal("unverified defaultdb accepted")
	}
	c, err := calculatePostgresConnectionCapacity(20, 3, 0)
	if err != nil || c.applicationSlots != 9 || c.operatorReserved != 8 {
		t.Fatal("unexpected native admission budget")
	}
}
