package main

import "net/url"

const home = "https://flygram15.up.railway.app/web/"

func trusted(s string) bool {
	u, e := url.Parse(s)
	return e == nil && u.Scheme == "https" && u.User == nil && u.Host == "flygram15.up.railway.app"
}
