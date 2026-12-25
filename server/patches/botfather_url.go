package bots

import (
    "net"
    "net/url"
    "strings"
    "unicode"

    "telesrv/internal/domain"
)

func flyMenuButton(input string) (domain.BotMenuButton, bool) {
    raw, label, _ := strings.Cut(strings.TrimSpace(input), "\n")
    raw, label = strings.TrimSpace(raw), strings.TrimSpace(label)
    if label == "" {
        label = "Открыть"
    }
    invalid := domain.BotMenuButton{}
    if len(raw) > domain.MaxBotMenuButtonURLLen || len(label) > domain.MaxBotMenuButtonTextLen ||
        strings.IndexFunc(label, unicode.IsControl) >= 0 || strings.IndexFunc(raw, unicode.IsSpace) >= 0 ||
        strings.Contains(raw, "\\") {
        return invalid, false
    }
    u, err := url.Parse(raw)
    if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil {
        return invalid, false
    }
    host := strings.ToLower(strings.TrimSuffix(u.Hostname(), "."))
    if ip := net.ParseIP(host); ip != nil {
        if !ip.IsGlobalUnicast() || ip.IsPrivate() || ip.IsLoopback() {
            return invalid, false
        }
    } else if !strings.Contains(host, ".") || strings.HasSuffix(host, ".localhost") || strings.HasSuffix(host, ".local") {
        return invalid, false
    }
    return domain.BotMenuButton{Type: domain.BotMenuButtonWebView, Text: label, URL: raw}, true
}
