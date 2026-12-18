package main

import (
	"bytes"
	"crypto/hmac"
	"crypto/md5"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"time"
)

const (
	appID       = "3dab98eee85b7ae8"
	appSecret   = "7569f96ceac7c333e981a9604865e413"
	globalBase  = "https://global.osaio.net"
	defaultWeb  = "https://app-eu.osaio.net"
	defaultWS   = "wss://ali-wss-eu.osaio.net/ws"
	userAgent   = "OSAIO_ANDROID_4.7.2_688"
)

func hmacHex(key, msg string) string {
	m := hmac.New(sha256.New, []byte(key))
	m.Write([]byte(msg))
	return hex.EncodeToString(m.Sum(nil))
}
func signWithoutToken(ts int64) string {
	return base64.StdEncoding.EncodeToString([]byte(hmacHex(appSecret, fmt.Sprintf("%s%d", appID, ts))))
}
func signWithToken(ts int64, uid, token string) string {
	return base64.StdEncoding.EncodeToString([]byte(hmacHex(appSecret, fmt.Sprintf("%s%d%s%s", appID, ts, uid, token))))
}

type Cloud struct {
	web       string
	wsURL     string
	country   string
	phoneCode string
	uid       string
	apiToken  string
	hc        *http.Client
}

func NewCloud(country, phoneCode string) *Cloud {
	return &Cloud{web: defaultWeb, wsURL: defaultWS, country: country, phoneCode: phoneCode,
		hc: &http.Client{Timeout: 20 * time.Second}}
}

func (c *Cloud) do(method, urlStr string, headers map[string]string, body []byte) (map[string]any, error) {
	var rdr io.Reader
	if body != nil {
		rdr = bytes.NewReader(body)
	}
	req, err := http.NewRequest(method, urlStr, rdr)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", userAgent)
	req.Header.Set("Accept-Encoding", "identity")
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	resp, err := c.hc.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(resp.Body)
	var j map[string]any
	if err := json.Unmarshal(raw, &j); err != nil {
		return nil, fmt.Errorf("json parse: %v body=%s", err, string(raw[:min(200, len(raw))]))
	}
	return j, nil
}

func min(a, b int) int { if a < b { return a }; return b }

func (c *Cloud) h1() map[string]string {
	ts := time.Now().Unix()
	return map[string]string{"appid": appID, "timestamp": strconv.FormatInt(ts, 10), "sign": signWithoutToken(ts), "ApiSignType": "1"}
}
func (c *Cloud) h2() map[string]string {
	ts := time.Now().Unix()
	return map[string]string{"appid": appID, "timestamp": strconv.FormatInt(ts, 10),
		"sign": signWithToken(ts, c.uid, c.apiToken), "ApiSignType": "2", "uid": c.uid, "api-token": c.apiToken, "timeout": "10"}
}

func (c *Cloud) GetBaseURL(account string) {
	h := c.h1()
	h["BaseUrlName"] = "global"
	u := globalBase + "/v2/account/get-baseurl?" + url.Values{"account": {account}, "country": {c.country}}.Encode()
	j, err := c.do("GET", u, h, nil)
	if err != nil {
		fmt.Println("[get-baseurl] skipped:", err)
		return
	}
	if data, ok := j["data"].(map[string]any); ok {
		if w, ok := data["web"].(string); ok && w != "" {
			c.web = trimV2(w)
		}
		if ws, ok := data["ws"].(string); ok && ws != "" {
			c.wsURL = ws
		}
		fmt.Printf("[get-baseurl] region=%v web=%s ws=%s\n", data["region"], c.web, c.wsURL)
	}
}

func trimV2(s string) string {
	if len(s) > 3 && s[len(s)-3:] == "/v2" {
		return s[:len(s)-3]
	}
	return s
}

func (c *Cloud) Login(account, password string) error {
	pwd := fmt.Sprintf("%x", md5.Sum([]byte(password)))
	body, _ := json.Marshal(map[string]any{
		"account": account, "country": c.country, "password": pwd,
		"phone_brand": "OSAIO-GO", "phone_code": c.phoneCode, "timezone_name": "Europe/Rome", "zone": 1.0,
	})
	h := c.h1()
	h["Content-Type"] = "application/json; charset=UTF-8"
	h["BaseUrlName"] = "web"
	j, err := c.do("POST", c.web+"/v2/login/login", h, body)
	if err != nil {
		return err
	}
	if code, _ := j["code"].(float64); code != 1000 {
		return fmt.Errorf("login code=%v msg=%v", j["code"], j["msg"])
	}
	data := j["data"].(map[string]any)
	c.uid, _ = data["uid"].(string)
	c.apiToken, _ = data["api_token"].(string)
	fmt.Printf("[login] OK uid=%s\n", c.uid)
	return nil
}

type Device struct {
	UUID  string `json:"uuid"`
	Name  string `json:"name"`
	Type  string `json:"type"`
	Model int    `json:"model_type"`
	Online int   `json:"online"`
}

func (c *Cloud) DeviceList() ([]Device, error) {
	h := c.h2()
	h["BaseUrlName"] = "web_baseurl"
	j, err := c.do("GET", c.web+"/v2/device/list?per_page=100&page=1", h, nil)
	if err != nil {
		return nil, err
	}
	if code, _ := j["code"].(float64); code != 1000 {
		return nil, fmt.Errorf("device/list code=%v", j["code"])
	}
	raw, _ := json.Marshal(j["data"].(map[string]any)["data"])
	var devs []Device
	json.Unmarshal(raw, &devs)
	return devs, nil
}

type VideoCall struct {
	SessionID string `json:"session_id"`
	Expired   int64  `json:"expired"`
	DeviceICEs []ICE `json:"device_ices"`
	UserICEs   []ICE `json:"user_ices"`
}
type ICE struct {
	URL      string `json:"iceurl"`
	Username string `json:"username"`
	Password string `json:"password"`
}

func (c *Cloud) VideoCall(deviceID string) (*VideoCall, error) {
	h := c.h2()
	h["Content-Type"] = "application/json; charset=utf-8"
	h["BaseUrlName"] = "web_baseurl"
	body, _ := json.Marshal(map[string]any{"device_id": deviceID})
	j, err := c.do("POST", c.web+"/v2/webrtcsession/user/videocall", h, body)
	if err != nil {
		return nil, err
	}
	if code, _ := j["code"].(float64); code != 1000 {
		return nil, fmt.Errorf("videocall code=%v", j["code"])
	}
	raw, _ := json.Marshal(j["data"])
	var vc VideoCall
	json.Unmarshal(raw, &vc)
	return &vc, nil
}
