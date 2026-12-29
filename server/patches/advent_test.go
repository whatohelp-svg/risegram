package postgres

import (
	"context"
	"github.com/jackc/pgx/v5"
	"testing"
	"time"
)

func TestAdventOdds(t *testing.T) {
	counts := map[adventPrize]int{}
	for i := 0; i < 100000; i++ {
		p, e := adventPick(i)
		if e != nil || p.stars*p.gram != 0 {
			t.Fatal(i, p, e)
		}
		counts[p]++
	}
	if len(counts) != len(adventPrizes) {
		t.Fatal("unreachable outcome")
	}
	for _, p := range adventPrizes {
		if counts[p] != p.weight {
			t.Fatal(p, counts[p])
		}
	}
}
func TestAdventPayments(t *testing.T) {
	pool := testPool(t)
	ctx := context.Background()
	if _, e := pool.Exec(ctx, WinterDDL); e != nil {
		t.Fatal(e)
	}
	u := createTestUser(t, ctx, NewUserStore(pool), "+1781"+randomSuffix(t)+"05", "Advent", "")
	start := time.Date(2026, 12, 29, 0, 0, 0, 0, adventZone)
	call := func(offset int, op, target string, session int64, prize adventPrize, commit bool) (flyRow, error) {
		tx, e := pool.BeginTx(ctx, pgx.TxOptions{})
		if e != nil {
			return nil, e
		}
		defer tx.Rollback(ctx)
		out, e := adventAt(ctx, tx, u.ID, op, target, session, start, start.Add(time.Duration(offset)*time.Second), func() (adventPrize, error) { return prize, nil })
		if e == nil && commit {
			e = tx.Commit(ctx)
		}
		return out, e
	}
	check := func(at int, op, target string, sid int64) flyRow {
		t.Helper()
		out, e := call(at, op, target, sid, adventPrize{}, true)
		if e != nil {
			t.Fatal(op, target, e)
		}
		return out
	}
	for _, bad := range []string{"2026-12-29/2", "2026-12-28/1", "2026-12-29/-1", "2026-12-29/22"} {
		if _, e := call(0, "advent_claim", bad, 1, adventPrize{}, true); e == nil {
			t.Fatal("invalid claim", bad)
		}
	}
	check(0, "advent_start", "", 1)
	for i := 1; i <= 10; i++ {
		check(60*i, "advent_tick", "", 1)
	}
	check(600, "advent_stop", "", 1)
	check(3200, "advent_start", "", 2)
	for i := 1; i <= 9; i++ {
		check(3200+60*i, "advent_tick", "", 2)
		check(3200+60*i+1, "advent_tick", "", 1)
	}
	if s := check(3745, "advent", "", 1)["seconds"]; s != 1140 {
		t.Fatal("elapsed", s)
	}
	if check(3800, "advent_tick", "", 2)["done"] != true {
		t.Fatal("20 minutes not saved")
	}
	days := check(2*86400, "advent", "", 1)["days"].([]flyRow)
	if len(days) != 21 || days[0]["state"] != "saved" || days[1]["state"] != "missed" || days[2]["state"] != "today" {
		t.Fatal(days)
	}
	if _, e := call(2*86400, "advent_claim", "2026-12-29/2", 1, adventPrize{}, true); e == nil {
		t.Fatal("expired")
	}
	if _, e := call(2*86400, "advent_claim", "2026-12-29/1", 2, adventPrize{stars: 100000}, false); e != nil {
		t.Fatal(e)
	}
	replies := make(chan error, 8)
	for i := 0; i < 8; i++ {
		go func() {
			_, e := call(2*86400, "advent_claim", "2026-12-29/1", 1, adventPrize{stars: 100}, true)
			replies <- e
		}()
	}
	for i := 0; i < 8; i++ {
		if e := <-replies; e != nil {
			t.Fatal(e)
		}
	}
	if _, e := call(2*86400, "advent_claim", "2026-12-29/3", 1, adventPrize{gram: 1000}, true); e != nil {
		t.Fatal(e)
	}
	check(3*86400, "advent_claim", "2026-12-29/4", 1)
	out, e := call(3*86400, "advent_claim", "2026-12-29/4", 2, adventPrize{gram: 1}, true)
	if e != nil || out["days"].([]flyRow)[3]["gram"] != 0 {
		t.Fatal("reroll", e)
	}
	var stars, ton, ns, nt int64
	if e = pool.QueryRow(ctx, `SELECT balance,balance_nanoton,(select count(*) from stars_transactions where user_id=$1),(select count(*) from ton_transactions where user_id=$1)
 FROM stars_balances JOIN ton_balances USING(user_id) WHERE user_id=$1`, u.ID).Scan(&stars, &ton, &ns, &nt); e != nil || stars != 100 || ton != 1000000000000 || ns != 1 || nt != 1 {
		t.Fatal(stars, ton, ns, nt, e)
	}
	if check(21*86400, "advent", "", 1)["today"] != 22 {
		t.Fatal("wrong season boundary")
	}
}

func TestAdventLaunch(t *testing.T) {
	for release, want := range map[string]string{
		"2026-12-30T18:59:59Z":      "2026-12-31T00:00:00+05:00",
		"2026-12-30T19:00:00Z":      "2027-01-01T00:00:00+05:00",
		"2026-12-31T23:59:59+05:00": "2027-01-01T00:00:00+05:00",
	} {
		start, err := adventStart(release)
		if err != nil || start.Format(time.RFC3339) != want {
			t.Fatal(release, start, err)
		}
	}
	for _, release := range []string{"", "now", "2026-12-31"} {
		out, err := FlyAdvent(context.Background(), nil, 1, "advent_claim", "", 1, time.Now(), release)
		if err != nil || out["enabled"] != false {
			t.Fatal(release, err)
		}
	}
}
