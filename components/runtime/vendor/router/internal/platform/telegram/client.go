package telegram

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"path"
	"strings"
	"time"
)

var errDefiniteTelegramFailure = errors.New("telegram definite non-delivery")

const OfficialBaseURL = "https://api.telegram.org"

type HTTPClient struct {
	BaseURL string
	Token   string
	Client  *http.Client
}

func NewOfficialHTTPClient(token string) (HTTPClient, error) {
	if token == "" || strings.ContainsAny(token, "/ \t\r\n") {
		return HTTPClient{}, fmt.Errorf("telegram token rejected")
	}
	return HTTPClient{BaseURL: OfficialBaseURL, Token: token, Client: &http.Client{Timeout: 70 * time.Second}}, nil
}

func (c HTTPClient) httpClient() *http.Client {
	if c.Client == nil {
		return &http.Client{
			Timeout:       70 * time.Second,
			CheckRedirect: rejectRedirect,
		}
	}
	clone := *c.Client
	clone.CheckRedirect = rejectRedirect
	return &clone
}

func rejectRedirect(_ *http.Request, _ []*http.Request) error {
	return http.ErrUseLastResponse
}

type apiResponse struct {
	OK          bool            `json:"ok"`
	Result      json.RawMessage `json:"result"`
	ErrorCode   int             `json:"error_code"`
	Description string          `json:"description"`
}

func (c HTTPClient) call(ctx context.Context, method string, request any, result any) error {
	if c.BaseURL == "" || c.Token == "" || strings.ContainsAny(c.Token, "/ \t\r\n") {
		return fmt.Errorf("telegram client is not configured")
	}
	body, err := json.Marshal(request)
	if err != nil {
		return fmt.Errorf("telegram request invalid")
	}
	base, err := url.Parse(strings.TrimRight(c.BaseURL, "/"))
	if err != nil || base.Scheme == "" || base.Host == "" {
		return fmt.Errorf("telegram base URL invalid")
	}
	base.Path = path.Join(base.Path, "bot"+c.Token, method)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, base.String(), bytes.NewReader(body))
	if err != nil {
		return fmt.Errorf("telegram request invalid")
	}
	req.Header.Set("Content-Type", "application/json")
	h := c.httpClient()
	resp, err := h.Do(req)
	if err != nil {
		return fmt.Errorf("telegram transport failed")
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, 2<<20))
	if err != nil {
		return fmt.Errorf("telegram response failed")
	}
	if resp.StatusCode == http.StatusTooManyRequests || resp.StatusCode >= 500 {
		return fmt.Errorf("%w: service retryable", errDefiniteTelegramFailure)
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("%w: request rejected", errDefiniteTelegramFailure)
	}
	var envelope apiResponse
	if json.Unmarshal(raw, &envelope) != nil {
		return fmt.Errorf("telegram response invalid")
	}
	if !envelope.OK {
		return fmt.Errorf("%w: API rejected request", errDefiniteTelegramFailure)
	}
	if result != nil && json.Unmarshal(envelope.Result, result) != nil {
		return fmt.Errorf("telegram response invalid")
	}
	return nil
}

func (c HTTPClient) GetUpdates(ctx context.Context, offset int64, timeoutSeconds int) ([]wireUpdate, error) {
	if timeoutSeconds < 0 || timeoutSeconds > 60 {
		return nil, fmt.Errorf("telegram poll timeout invalid")
	}
	var updates []wireUpdate
	err := c.call(ctx, "getUpdates", map[string]any{
		"offset":          offset,
		"timeout":         timeoutSeconds,
		"allowed_updates": []string{"message"},
	}, &updates)
	return updates, err
}

func (c HTTPClient) filePath(ctx context.Context, fileID string) (string, error) {
	if fileID == "" {
		return "", ErrMalformed
	}
	var result struct {
		FilePath string `json:"file_path"`
	}
	if err := c.call(ctx, "getFile", map[string]string{"file_id": fileID}, &result); err != nil {
		return "", err
	}
	clean := path.Clean(result.FilePath)
	if clean == "." || clean == "/" || strings.HasPrefix(clean, "../") || path.IsAbs(clean) {
		return "", ErrMalformed
	}
	return clean, nil
}

func (c HTTPClient) Download(ctx context.Context, fileID string, maxBytes int64) ([]byte, string, error) {
	if maxBytes <= 0 {
		return nil, "", ErrTooLarge
	}
	filePath, err := c.filePath(ctx, fileID)
	if err != nil {
		return nil, "", err
	}
	base, err := url.Parse(strings.TrimRight(c.BaseURL, "/"))
	if err != nil || base.Scheme == "" || base.Host == "" {
		return nil, "", fmt.Errorf("telegram base URL invalid")
	}
	base.Path = path.Join(base.Path, "file", "bot"+c.Token, filePath)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, base.String(), nil)
	if err != nil {
		return nil, "", fmt.Errorf("telegram download request invalid")
	}
	h := c.httpClient()
	resp, err := h.Do(req)
	if err != nil {
		return nil, "", fmt.Errorf("telegram download transport failed")
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, "", fmt.Errorf("telegram download rejected")
	}
	if resp.ContentLength > maxBytes {
		return nil, "", ErrTooLarge
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, maxBytes+1))
	if err != nil {
		return nil, "", fmt.Errorf("telegram download failed")
	}
	if int64(len(data)) > maxBytes {
		return nil, "", ErrTooLarge
	}
	return data, resp.Header.Get("Content-Type"), nil
}
