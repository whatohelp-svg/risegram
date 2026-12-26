package rpc

import (
    "testing"
    "github.com/iamxvbaba/td/tg"
)

func TestFlyAndroidCloudPasswordClear(t *testing.T) {
    in := tg.AccountPasswordInputSettings{Flags: 3, NewAlgo: &tg.PasswordKdfAlgoUnknown{}}
    out, err := flyPasswordUpdateSettings(in)
    if err != nil || out.HasEmail || out.NewAlgo != nil || len(out.NewPasswordHash) != 0 {
        t.Fatalf("clear: %v",err)
    }
    if _,err := domainPasswordInputSettings(in); err == nil {t.Fatal("recovery contract changed")}
    in.NewPasswordHash = []byte{1}
    if _,err := flyPasswordUpdateSettings(in); err == nil {t.Fatal("unknown algorithm accepted for new password")}
    in = tg.AccountPasswordInputSettings{Flags: 2, Email:""}
    if out,err := flyPasswordUpdateSettings(in); err != nil || !out.HasEmail {t.Fatal("email-only update treated as a reset")}
}
