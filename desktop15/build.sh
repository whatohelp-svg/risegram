#!/bin/sh
set -eu
go test ./...
go run github.com/akavel/rsrc@v0.10.2 -arch amd64 -ico ../platform-portal/favicon.ico -o icon_windows_amd64.syso
CGO_ENABLED=0 GOOS=windows GOARCH=amd64 go build -buildvcs=false -trimpath -ldflags="-H windowsgui -s -w" -o FlyGram-15-Windows-x64.exe .
