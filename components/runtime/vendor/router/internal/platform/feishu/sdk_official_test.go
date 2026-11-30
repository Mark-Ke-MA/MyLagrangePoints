package feishu

import (
	"bytes"
	"context"
	"io"
	"net/http"
	"strings"
	"testing"
)

func TestOfficialSDKConstructionIsOfflineAndFailClosed(t *testing.T) {
	if _, err := NewOfficialSDK("", "", ""); err == nil {
		t.Fatal("empty credentials accepted")
	}
	sdk, err := NewOfficialSDK("synthetic-app", "synthetic-secret", "synthetic-account")
	if err != nil || sdk.api == nil {
		t.Fatal("offline SDK construction failed")
	}
}

type sdkRoundTripFunc func(*http.Request) (*http.Response, error)

func (f sdkRoundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

type trackedBody struct {
	io.Reader
	closed bool
}

func (b *trackedBody) Close() error { b.closed = true; return nil }

func TestOfficialHTTPTransportBoundsAndRejectsRedirects(t *testing.T) {
	t.Run("large content length closes body", func(t *testing.T) {
		body := &trackedBody{Reader: strings.NewReader("x")}
		client := newOfficialHTTPClient(sdkRoundTripFunc(func(*http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: 200, Body: body, Header: make(http.Header), ContentLength: officialHTTPResponseLimit + 1}, nil
		}))
		req, _ := http.NewRequestWithContext(context.Background(), http.MethodGet, "https://open.feishu.cn/resource", nil)
		if _, err := client.Do(req); err == nil || !body.closed {
			t.Fatal("declared oversized body was not rejected and closed")
		}
	})
	t.Run("chunked body is bounded before SDK ReadAll", func(t *testing.T) {
		payload := bytes.Repeat([]byte{'x'}, int(officialHTTPResponseLimit+1024))
		client := newOfficialHTTPClient(sdkRoundTripFunc(func(*http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: 200, Body: io.NopCloser(bytes.NewReader(payload)), Header: make(http.Header), ContentLength: -1}, nil
		}))
		req, _ := http.NewRequestWithContext(context.Background(), http.MethodGet, "https://open.feishu.cn/resource", nil)
		response, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		raw, err := io.ReadAll(response.Body)
		response.Body.Close()
		if err != nil || int64(len(raw)) != officialHTTPResponseLimit {
			t.Fatal("chunked body was not transport-bounded")
		}
	})
	t.Run("redirect target and unexpected host are not accessed", func(t *testing.T) {
		calls := 0
		client := newOfficialHTTPClient(sdkRoundTripFunc(func(req *http.Request) (*http.Response, error) {
			calls++
			header := make(http.Header)
			header.Set("Location", "https://example.invalid/capture")
			return &http.Response{StatusCode: http.StatusFound, Body: io.NopCloser(strings.NewReader("")), Header: header, Request: req}, nil
		}))
		req, _ := http.NewRequestWithContext(context.Background(), http.MethodGet, "https://open.feishu.cn/resource", nil)
		response, err := client.Do(req)
		if err != nil || response.StatusCode != http.StatusFound || calls != 1 {
			t.Fatal("redirect policy failed")
		}
		response.Body.Close()
		bad, _ := http.NewRequestWithContext(context.Background(), http.MethodGet, "https://example.invalid/resource", nil)
		if _, err := client.Do(bad); err == nil || calls != 1 {
			t.Fatal("unexpected host reached transport")
		}
	})
	t.Run("normal token and reply JSON remains readable", func(t *testing.T) {
		client := newOfficialHTTPClient(sdkRoundTripFunc(func(req *http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"code":0}`)), Header: make(http.Header), ContentLength: 10, Request: req}, nil
		}))
		for _, rawURL := range []string{"https://accounts.feishu.cn/token", "https://open.feishu.cn/reply"} {
			req, _ := http.NewRequestWithContext(context.Background(), http.MethodPost, rawURL, nil)
			response, err := client.Do(req)
			if err != nil {
				t.Fatal(err)
			}
			raw, _ := io.ReadAll(response.Body)
			response.Body.Close()
			if string(raw) != `{"code":0}` {
				t.Fatal("normal JSON changed")
			}
		}
	})
}
