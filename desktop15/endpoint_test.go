package main

import "testing"

func TestSite(t *testing.T) {
	if !trusted(home) || !trusted(home+"#123") {
		t.Fatal("wrong FlyGram desktop origin")
	}
	for _, u := range []string{"http://127.0.0.1:18086", "http://flygram15.up.railway.app", "https://flygram15.up.railway.app.invalid/", "https://flygram15.up.railway.app@other.example", "file:///tmp/x"} {
		if trusted(u) {
			t.Fatal(u)
		}
	}
}
