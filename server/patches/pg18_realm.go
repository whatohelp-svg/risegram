package postgres

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"net/url"
	"os"
	"regexp"
	"sync/atomic"
	"time"

	"github.com/jackc/pgx/v5"
)

var verifiedLedger atomic.Pointer[[32]byte]

func applyLedgerBudget(c *postgresConnectionCapacity, dsn string) {
	pin := verifiedLedger.Load()
	if pin != nil && *pin == sha256.Sum256([]byte(dsn)) && c.maxConnections == 15 &&
		c.superuserReserved == 3 && c.serverReserved == 0 {
		// Seven admitted sessions including the controller. Leave two for the bot
		// and three for monitoring and maintenance, plus server reservations.
		c.operatorReserved = 5
		c.applicationSlots = 7
	}
}

// Resolve only an explicit migration override. Keep the legacy DSN for rollback.
func FlyGramLedger(ctx context.Context, legacy string, min, max int) (string, func(), error) {
	noop := func() {}
	raw := os.Getenv("FLYGRAM_AIVEN_URL")
	expected := os.Getenv("FLYGRAM_AIVEN_REALM_SHA256")
	pin := os.Getenv("FLYGRAM_AIVEN_ENDPOINT_SHA256")
	ca := os.Getenv("FLYGRAM_AIVEN_CA")
	if raw == "" && expected == "" && pin == "" && ca == "" {
		return legacy, noop, nil
	}
	fail := errors.New("invalid FlyGram migration endpoint or pool")
	u, err := url.Parse(raw)
	if err != nil || (u.Scheme != "postgres" && u.Scheme != "postgresql") || u.User == nil || u.Path != "/defaultdb" ||
		u.Fragment != "" || !regexp.MustCompile(`^[a-z0-9.-]+\.aivencloud\.com:[0-9]+$`).MatchString(u.Host) ||
		!regexp.MustCompile("^[0-9a-f]{64}$").MatchString(expected) ||
		os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT") != "1" || min != 1 || max != 3 || ca == "" ||
		os.Getenv("PGSERVICE") != "" || os.Getenv("PGHOSTADDR") != "" {
		return "", noop, fail
	}
	digest := sha256.Sum256([]byte(u.Host))
	if hex.EncodeToString(digest[:]) != pin {
		return "", noop, fail
	}
	q, err := url.ParseQuery(u.RawQuery)
	if err != nil {
		return "", noop, fail
	}
	for key := range q {
		if key != "sslmode" {
			return "", noop, fail
		}
	}
	f, err := os.CreateTemp("", "flygram-ca-*.pem")
	if err != nil {
		return "", noop, fail
	}
	cleanup := func() { _ = os.Remove(f.Name()) }
	_, writeErr := f.WriteString(ca)
	if f.Close() != nil || writeErr != nil {
		cleanup()
		return "", noop, fail
	}
	u.Path = "/flygram_fresh"
	q.Set("sslmode", "verify-full")
	q.Set("sslrootcert", f.Name())
	u.RawQuery = q.Encode()
	dsn := u.String()
	cfg, err := pgx.ParseConfig(dsn)
	if err != nil || cfg.Host != u.Hostname() || cfg.Database != "flygram_fresh" || len(cfg.Fallbacks) > 0 ||
		cfg.TLSConfig == nil || cfg.TLSConfig.InsecureSkipVerify || cfg.TLSConfig.ServerName != cfg.Host {
		cleanup()
		return "", noop, fail
	}
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	db, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		cleanup()
		return "", noop, errors.New("cannot verify FlyGram destination")
	}
	defer db.Close(ctx)
	var ok bool
	err = db.QueryRow(ctx, `SELECT current_database()='flygram_fresh'
 AND current_setting('max_connections')::int=15
 AND current_setting('superuser_reserved_connections')::int=3
 AND current_setting('reserved_connections')::int=0
 AND EXISTS(SELECT FROM flygram_relaunch.realm
 WHERE singleton AND encode(sha256(convert_to(generation,'UTF8')),'hex')=$1)`, expected).Scan(&ok)
	if err != nil || !ok {
		cleanup()
		return "", noop, errors.New("unexpected FlyGram realm or capacity")
	}
	verified := sha256.Sum256([]byte(dsn))
	verifiedLedger.Store(&verified)
	return dsn, cleanup, nil
}
