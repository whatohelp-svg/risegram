"""Keep the old stack unchanged. Only the fresh realm opts into these pins."""
from pathlib import Path

def replace(path, before, after):
    file = Path(path)
    data = file.read_text()
    assert data.count(before) == 1, path
    file.write_text(data.replace(before, after))

main = "cmd/telesrv/main.go"
replace(main, 'if claim, err := userStore.ClaimOfficialUsername(ctx, branding.ProductUsername()); err != nil {',
        '''if os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT") == "1" {
        // No public handle for the built-in notifications account on FlyGram.
    } else if claim, err := userStore.ClaimOfficialUsername(ctx, branding.ProductUsername()); err != nil {''')
replace("internal/domain/system.go", 'import (', 'import (\n "os"')
replace("internal/domain/system.go", 'func OfficialSystemUser() User {', '''func OfficialSystemUser() User {
    username := branding.ProductUsername()
    if os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT") == "1" { username = "" }''')
replace("internal/domain/system.go", "Username:   branding.ProductUsername(),", "Username:   username,")
replace(main, '''if os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT") == "1" {
				return nil, nil
			}
			rows, err := pool.Query(ctx, `SELECT alias''', '''if os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT") == "1" {
                owner := os.Getenv("FLYGRAM_NATIVE_OWNER_ID")
                if owner == "" { return nil,nil }
                rows,err:=pool.Query(ctx,`SELECT username,id,megagroup FROM channels
                    WHERE current_database()='flygram_fresh' AND creator_user_id::text=$1
                    AND NOT deleted AND NOT join_request AND
                    ((id=1 AND username='flygram' AND broadcast AND NOT megagroup)
                     OR (id=2 AND username='group' AND megagroup AND NOT broadcast))
                    ORDER BY id`,owner)
                if err!=nil {return nil,err}
                defer rows.Close()
                var pins []rpc.SignupChannel
                for rows.Next(){
                    var pin rpc.SignupChannel
                    if err:=rows.Scan(&pin.Alias,&pin.ChannelID,&pin.Group);err!=nil{return nil,err}
                    pins=append(pins,pin)
                }
                return pins,rows.Err()
			}
			rows, err := pool.Query(ctx, `SELECT alias''')

# App-issued virtual phone logins are independent of the collectible registry.
account = "internal/domain/account.go"
replace(account, 'MinLoginPhoneDigits = 4', 'MinLoginPhoneDigits = 3')
replace(account, 'import (', 'import (\n "os"')
replace(account, 'if len(digits) >= MinCollectiblePhoneLength &&', 'if len(digits) >= MinLoginPhoneDigits &&')
replace(account, 'digits := PhoneDigits(phone)\n\tif digits == "" {', '''digits := PhoneDigits(phone)
	if len(digits) < MinLoginPhoneDigits || (len(digits) > 15 && os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT") == "1") {''')

replace(main, 'migrationStatus, err := postgres.MigrateAndStatus(cfg.PostgresDSN)', '''ledger, releaseLedger, err := postgres.FlyGramLedger(ctx, cfg.PostgresDSN, cfg.PostgresMinConns, cfg.PostgresMaxConns)
if err != nil { return err }
defer releaseLedger()
cfg.PostgresDSN = ledger
migrationStatus, err := postgres.MigrateAndStatus(cfg.PostgresDSN)''')
replace("internal/store/postgres/postgres_connection_admission.go", 'c.capacity = capacity',
        'applyLedgerBudget(&capacity, c.dsn)\n\tc.capacity = capacity')
