package rpc

import (
    "github.com/iamxvbaba/td/tg"
    "telesrv/internal/domain"
)

func flyPasswordUpdateSettings(in tg.AccountPasswordInputSettings) (domain.PasswordInputSettings, error) {
    algo, set := in.GetNewAlgo()
    email, emailSet := in.GetEmail()
    if _, clear := algo.(*tg.PasswordKdfAlgoUnknown); set && clear && emailSet && email == "" &&
        len(in.NewPasswordHash) == 0 && in.Hint == "" && in.Flags == 3 {
        // Canonical empty update, processed by Account.UpdatePasswordSettings.
        return domain.PasswordInputSettings{}, nil
    }
    return domainPasswordInputSettings(in)
}
