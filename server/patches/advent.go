package postgres

import (
	"context"
	"crypto/rand"
	"fmt"
	"math/big"
	"time"

	"github.com/jackc/pgx/v5"
	"telesrv/internal/domain"
)

const AdventDDL = `CREATE TABLE IF NOT EXISTS fly_advent_days (
    season date NOT NULL, user_id bigint NOT NULL REFERENCES users(id),
    day smallint NOT NULL CHECK(day BETWEEN 1 AND 21),
    active_ms integer NOT NULL DEFAULT 0 CHECK(active_ms BETWEEN 0 AND 1200000),
    pulse timestamptz, session_id bigint, opened timestamptz,
    stars integer NOT NULL DEFAULT 0 CHECK(stars=0 OR stars BETWEEN 100 AND 100000),
    gram integer NOT NULL DEFAULT 0 CHECK(gram BETWEEN 0 AND 1000),
    CHECK(stars=0 OR gram=0), CHECK(opened IS NOT NULL OR (stars=0 AND gram=0)),
    PRIMARY KEY (season,user_id,day)
);`

const adventDays = 21

var adventZone = time.FixedZone("KZ", 5*3600)

type adventPrize struct{ stars, gram, weight int }

var adventPrizes = []adventPrize{
	{0, 0, 30000},
	{100, 0, 45000}, {500, 0, 8000}, {1000, 0, 1600}, {5000, 0, 320}, {10000, 0, 64}, {50000, 0, 14}, {100000, 0, 2},
	{0, 1, 12000}, {0, 5, 2400}, {0, 10, 480}, {0, 50, 96}, {0, 100, 19}, {0, 500, 4}, {0, 1000, 1},
}

func adventPick(ticket int) (adventPrize, error) {
	for _, p := range adventPrizes {
		if ticket >= 0 && ticket < p.weight {
			return p, nil
		}
		ticket -= p.weight
	}
	return adventPrize{}, errFlyInvalid
}

// The release timestamp is fixed across restarts and comes from the release
// record. A missing or malformed timestamp leaves the event closed.
func adventStart(released string) (time.Time, error) {
	at, err := time.Parse(time.RFC3339, released)
	if err != nil {
		return time.Time{}, err
	}
	y, m, d := at.In(adventZone).Date()
	return time.Date(y, m, d+1, 0, 0, 0, 0, adventZone), nil
}

// The authenticated RPC supplies the account, session and database clock.
func FlyAdvent(ctx context.Context, tx pgx.Tx, uid int64, op, target string, session int64, now time.Time, released string) (flyRow, error) {
	start, err := adventStart(released)
	if err != nil {
		return flyRow{"enabled": false}, nil
	}
	return adventAt(ctx, tx, uid, op, target, session, start, now, adventDraw)
}

func adventDraw() (adventPrize, error) {
	n, e := rand.Int(rand.Reader, big.NewInt(100000))
	if e != nil {
		return adventPrize{}, e
	}
	return adventPick(int(n.Int64()))
}

func adventAt(ctx context.Context, tx pgx.Tx, uid int64, op, target string, session int64, start, now time.Time, draw func() (adventPrize, error)) (flyRow, error) {
	if uid <= 0 {
		return nil, errFlyInvalid
	}
	season := start.Format(time.DateOnly)
	day := int(now.Sub(start)/(24*time.Hour)) + 1
	if now.Before(start) {
		day = 0
	}
	if day > adventDays {
		day = adventDays + 1
	}
	out := flyRow{"enabled": true, "season": season, "today": day, "now": now.Unix(), "next": start.AddDate(0, 0, day).Unix()}
	switch op {
	case "advent_start", "advent_tick", "advent_stop":
		if session == 0 {
			return nil, errFlyInvalid
		}
		if day == 0 || day > adventDays {
			return out, nil
		}
		var ms int
		// A start never backfills idle time. Late packets from a previous
		// session cannot extend or stop the current session.
		e := tx.QueryRow(ctx, `INSERT INTO fly_advent_days AS a(season,user_id,day,pulse,session_id)
            VALUES($1::text::date,$2,$3,CASE WHEN $6='advent_stop' THEN NULL ELSE $4::timestamptz END,$5)
            ON CONFLICT(season,user_id,day) DO UPDATE SET
              active_ms=least(1200000,a.active_ms+CASE WHEN $6<>'advent_start'
                AND a.session_id=$5 AND $4::timestamptz-a.pulse BETWEEN interval '0' AND interval '90 seconds'
                THEN floor(extract(epoch from ($4::timestamptz-a.pulse))*1000)::int ELSE 0 END),
              pulse=excluded.pulse,session_id=excluded.session_id
            WHERE a.opened IS NULL AND a.active_ms<1200000 AND (a.pulse IS NULL OR a.pulse<$4)
              AND ($6='advent_start' OR a.session_id=$5 OR a.pulse IS NULL OR a.pulse < $4::timestamptz-interval '90 seconds')
            RETURNING active_ms`, season, uid, day, now, session, op).Scan(&ms)
		if e == pgx.ErrNoRows {
			e = tx.QueryRow(ctx, `SELECT CASE WHEN opened IS NOT NULL THEN 1200000 ELSE active_ms END FROM fly_advent_days
              WHERE season=$1::text::date AND user_id=$2 AND day=$3`, season, uid, day).Scan(&ms)
		}
		out["done"] = ms >= 1200000
		return out, e
	case "advent_claim":
		// Include the season in the token to reject stale taps after rollover.
		claim := 0
		for d := 1; d <= adventDays; d++ {
			if target == fmt.Sprintf("%s/%d", season, d) {
				claim = d
				break
			}
		}
		if claim == 0 || claim > day {
			return nil, errFlyInvalid
		}
		if claim == day {
			if _, e := tx.Exec(ctx, `INSERT INTO fly_advent_days(season,user_id,day) VALUES($1::text::date,$2,$3)
                  ON CONFLICT DO NOTHING`, season, uid, claim); e != nil {
				return nil, e
			}
		}
		var opened bool
		e := tx.QueryRow(ctx, `SELECT opened IS NOT NULL FROM fly_advent_days WHERE season=$1::text::date
            AND user_id=$2 AND day=$3 AND (day=$4 OR active_ms>=1200000 OR opened IS NOT NULL) FOR UPDATE`,
			season, uid, claim, day).Scan(&opened)
		if e != nil {
			return nil, e
		}
		if !opened {
			p, e := draw()
			if e != nil {
				return nil, e
			}
			if _, e = tx.Exec(ctx, `UPDATE fly_advent_days SET opened=$4,stars=$5,gram=$6,pulse=NULL,session_id=NULL
               WHERE season=$1::text::date AND user_id=$2 AND day=$3`, season, uid, claim, now, p.stars, p.gram); e != nil {
				return nil, e
			}
			if p.stars+p.gram > 0 {
				prize := domain.StarGiftAmount{Currency: domain.StarGiftCurrencyStars, Amount: int64(p.stars)}
				if p.gram > 0 {
					prize = domain.StarGiftAmount{Currency: domain.StarGiftCurrencyTON, Amount: int64(p.gram) * 1000000000}
				}
				// Use the same wallet and transaction history as other internal credits.
				if e = NewStarGiftLifecycleStore(tx, nil, 0).creditLifecycleAmount(ctx, tx, uid, prize, domain.StarsReasonAdjust, domain.Peer{}, int(now.Unix()), "Адвент-календарь"); e != nil {
					return nil, e
				}
			}
		}
		out["claimed"] = claim
	case "advent":
	default:
		return nil, errFlyInvalid
	}
	entries := make([]flyRow, adventDays)
	for i := range entries {
		status := "locked"
		if i+1 < day {
			status = "missed"
		} else if i+1 == day {
			status = "today"
		}
		entries[i] = flyRow{"day": i + 1, "state": status}
	}
	rows, e := tx.Query(ctx, `SELECT day,active_ms,opened IS NOT NULL,stars,gram FROM fly_advent_days
       WHERE season=$1::text::date AND user_id=$2 ORDER BY day`, season, uid)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	for rows.Next() {
		var d, ms, stars, gram int
		var opened bool
		if e = rows.Scan(&d, &ms, &opened, &stars, &gram); e != nil {
			return nil, e
		}
		row := entries[d-1]
		if d == day {
			out["seconds"] = ms / 1000
		}
		if opened {
			row["state"] = "opened"
			row["stars"] = stars
			row["gram"] = gram
		} else if d < day && ms >= 1200000 {
			row["state"] = "saved"
		}
	}
	out["days"] = entries
	return out, rows.Err()
}

// This is only callable from an authorized, journaled self-credit transaction.
func FlyStudioCredit(ctx context.Context, tx pgx.Tx, actor, amount int64, now time.Time) error {
	if actor <= 0 || amount < 1 || amount > 1000000 {
		return errFlyInvalid
	}
	prize := domain.StarGiftAmount{Currency: domain.StarGiftCurrencyStars, Amount: amount}
	return NewStarGiftLifecycleStore(tx, nil, 0).creditLifecycleAmount(ctx, tx, actor, prize, domain.StarsReasonAdjust, domain.Peer{}, int(now.Unix()), "FlyGram Admin")
}
