package main

import (
	"encoding/json"
	"fmt"
	"math/rand"
	"net/http"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

// protocol constants (from WebSocketApiKt)
const (
	cmdSdpOffer     = "service.SdpOffer"
	cmdIceCandidate = "service.IceCandidate"
	cmdSwitch       = "service.Switch"
	evtSdpAnswer1   = "response.SdpAnswer"
	evtSdpAnswer2   = "event.SdpAnswer"
	evtIce1         = "event.IceCandidate"
	evtIce2         = "response.IceCandidate"
)

type wsMsg struct {
	Method      string         `json:"method"`
	MsgID       string         `json:"msg_id"`
	Ver         string         `json:"ver"`
	Origin      int            `json:"origin"`
	Time        int64          `json:"time"`
	UUID        string         `json:"uuid"`
	DeviceModel string         `json:"device_model"`
	Data        map[string]any `json:"data"`
}

type Signaling struct {
	conn  *websocket.Conn
	uuid  string
	model string
	seq   int
	mu    sync.Mutex
	onMsg func(method string, data map[string]any)
}

func msgID(seq int) string {
	return fmt.Sprintf("ad-%015d-%d", rand.Int63n(1e15), seq)
}

func Connect(wsURL, apiToken, uid, phoneCode string) (*Signaling, error) {
	h := http.Header{}
	h.Set("api_token", apiToken)
	h.Set("phone_code", phoneCode)
	h.Set("appid", appID)
	h.Set("uid", uid)
	h.Set("User-Agent", userAgent)
	d := websocket.Dialer{HandshakeTimeout: 15 * time.Second}
	conn, resp, err := d.Dial(wsURL, h)
	if err != nil {
		code := 0
		if resp != nil {
			code = resp.StatusCode
		}
		return nil, fmt.Errorf("ws dial (http %d): %v", code, err)
	}
	s := &Signaling{conn: conn}
	go s.readLoop()
	fmt.Println("[ws] connected to", wsURL)
	return s, nil
}

func (s *Signaling) readLoop() {
	for {
		_, raw, err := s.conn.ReadMessage()
		if err != nil {
			fmt.Println("[ws] closed:", err)
			return
		}
		var m wsMsg
		if err := json.Unmarshal(raw, &m); err != nil {
			continue
		}
		if s.onMsg != nil {
			s.onMsg(m.Method, m.Data)
		}
	}
}

func (s *Signaling) send(method string, data map[string]any) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.seq++
	m := wsMsg{Method: method, MsgID: msgID(s.seq), Ver: "1.0", Origin: 1,
		Time: time.Now().Unix(), UUID: s.uuid, DeviceModel: s.model, Data: data}
	raw, _ := json.Marshal(m)
	return s.conn.WriteMessage(websocket.TextMessage, raw)
}
