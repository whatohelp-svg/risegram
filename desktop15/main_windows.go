package main

import (
	"github.com/wailsapp/go-webview2/pkg/edge"
	"github.com/wailsapp/go-webview2/webviewloader"
	"golang.org/x/sys/windows"
	"os"
	"path/filepath"
	"unsafe"
)

var dll = windows.NewLazySystemDLL("user32.dll")
var def = dll.NewProc("DefWindowProcW")
var browser *edge.Chromium

type windowClass struct {
	Style                              uint32
	Callback                           uintptr
	ClassExtra, WindowExtra            int32
	Instance, Icon, Cursor, Background uintptr
	Menu, Name                         *uint16
}
type message struct {
	hwnd    uintptr
	id      uint32
	w, l    uintptr
	time    uint32
	x, y    int32
	private uint32
}

func wide(s string) *uint16 { p, _ := windows.UTF16PtrFromString(s); return p }
func alert(s string) {
	dll.NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(wide(s))), uintptr(unsafe.Pointer(wide("FlyGram 15.0"))), 0x10)
}
func process(hwnd, msg, w, l uintptr) uintptr {
	switch msg {
	case 2:
		if browser != nil {
			browser.ShuttingDown()
		}
		dll.NewProc("PostQuitMessage").Call(0)
		return 0
	case 5:
		if browser != nil && w != 1 {
			browser.Resize()
		}
	case 7:
		if browser != nil {
			browser.Focus()
		}
	case 3:
		if browser != nil {
			browser.NotifyParentWindowPositionChanged()
		}
	}
	r, _, _ := def.Call(hwnd, msg, w, l)
	return r
}
func main() {
	if _, e := webviewloader.GetAvailableCoreWebView2BrowserVersionString(""); e != nil {
		alert("Установите Microsoft Edge WebView2 Runtime или откройте " + home)
		return
	}
	root, e := os.UserCacheDir()
	if e != nil {
		alert("Недоступна папка профиля.")
		return
	}
	profile := filepath.Join(root, "FlyGram", "Desktop15")
	if e = os.MkdirAll(profile, 0700); e != nil {
		alert("Не удалось создать профиль FlyGram.")
		return
	}
	h, _, _ := windows.NewLazySystemDLL("kernel32.dll").NewProc("GetModuleHandleW").Call(0)
	name := wide("FlyGramDesktop15")
	icon, _, _ := dll.NewProc("LoadIconW").Call(h, 1)
	cursor, _, _ := dll.NewProc("LoadCursorW").Call(0, 32512)
	cls := windowClass{Callback: windows.NewCallback(process), Instance: h, Icon: icon, Cursor: cursor, Background: 6, Name: name}
	if a, _, _ := dll.NewProc("RegisterClassW").Call(uintptr(unsafe.Pointer(&cls))); a == 0 {
		alert("Не удалось создать окно.")
		return
	}
	width, _, _ := dll.NewProc("GetSystemMetrics").Call(0)
	height, _, _ := dll.NewProc("GetSystemMetrics").Call(1)
	dx, dy := min(width*9/10, 1180), min(height*9/10, 800)
	hwnd, _, _ := dll.NewProc("CreateWindowExW").Call(0, uintptr(unsafe.Pointer(name)), uintptr(unsafe.Pointer(wide("FlyGram 15.0"))), 0x00cf0000, (width-dx)/2, (height-dy)/2, dx, dy, 0, 0, h, 0)
	if hwnd == 0 {
		alert("Не удалось открыть FlyGram.")
		return
	}
	v := edge.NewChromium()
	v.DataPath = profile
	v.SetErrorCallback(func(err error) {
		alert("Сбой WebView2. Откройте " + home + " в браузере.")
		os.Exit(1)
	})
	v.WebResourceRequestedCallback = func(r *edge.ICoreWebView2WebResourceRequest, a *edge.ICoreWebView2WebResourceRequestedEventArgs) {
		s, err := r.GetUri()
		if err == nil && trusted(s) {
			return
		}
		denied, err := v.Environment().CreateWebResourceResponse([]byte("FlyGram: external page blocked."), 403, "Forbidden", "Content-Type: text/plain")
		if err != nil {
			return
		}
		defer denied.Release()
		a.PutResponse(denied)
	}
	if !v.Embed(hwnd) {
		alert("Не удалось запустить WebView2.")
		return
	}
	browser = v
	v.AddWebResourceRequestedFilter("*", edge.COREWEBVIEW2_WEB_RESOURCE_CONTEXT_DOCUMENT)
	v.PutIsGeneralAutofillEnabled(false)
	v.PutIsPasswordAutosaveEnabled(false)
	if settings, err := v.GetSettings(); err == nil {
		settings.PutAreDevToolsEnabled(false)
		settings.PutIsStatusBarEnabled(false)
	}
	v.Resize()
	v.Navigate(home)
	dll.NewProc("ShowWindow").Call(hwnd, 5)
	dll.NewProc("UpdateWindow").Call(hwnd)
	get := dll.NewProc("GetMessageW")
	trans := dll.NewProc("TranslateMessage")
	dispatch := dll.NewProc("DispatchMessageW")
	var m message
	for {
		p := uintptr(unsafe.Pointer(&m))
		result, _, _ := get.Call(p, 0, 0, 0)
		if int32(result) <= 0 {
			break
		}
		trans.Call(p)
		dispatch.Call(p)
	}
}
