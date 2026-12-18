// CyberEcho replacement for osaio-ha's main.go (v0.2): ONE Osaio login, camera sessions
// only while someone wants them (Wi-Fi), a tiny control API on 127.0.0.1 for MediaMTX's
// runOnDemand and for cucina-app's snapshots. cloud.go/signaling.go/media.go/compactsdp.go
// are upstream, unchanged.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"math/rand"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
	"unicode"
)

const (
	snapFresh  = 3 * time.Second  // a snapshot younger than this is served as is
	snapLease  = 20 * time.Second // a snapshot request keeps the camera on this long
	closeAfter = 15 * time.Second // nobody wants it for this long: stop the session
)

func envOr(flagVal, envKey string) string {
	if flagVal != "" {
		return flagVal
	}
	return os.Getenv(envKey)
}

type cam struct {
	dev  Device
	id   string // stream/path name: slug of the Osaio name ("Ingresso" -> "ingresso")
	port int    // local RTP port handed to ffmpeg

	mu        sync.Mutex
	stop      chan struct{} // non-nil while a session goroutine runs
	holds     int
	leaseTill time.Time
	idleSince time.Time
	snap      []byte
	snapAt    time.Time
	snapBusy  chan struct{}
}

type bridge struct {
	mu        sync.Mutex // guards cloud (re-login replaces it)
	cloud     *Cloud
	email     string
	pass      string
	country   string
	ffmpeg    string
	rtspBase  string
	mtxAPI    string
	cams      map[string]*cam
	order     []string
	lastLogin time.Time
}

func slug(s string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(s) {
		switch {
		case r >= 'a' && r <= 'z', r >= '0' && r <= '9':
			b.WriteRune(r)
		case unicode.IsSpace(r) || r == '-' || r == '_':
			b.WriteRune('_')
		}
	}
	return strings.Trim(b.String(), "_")
}

func (b *bridge) login() error {
	b.mu.Lock()
	if time.Since(b.lastLogin) < 5*time.Minute {
		b.mu.Unlock()
		return fmt.Errorf("re-login skipped: last one under 5 min ago")
	}
	b.lastLogin = time.Now()
	b.mu.Unlock()
	c := NewCloud(b.country, fmt.Sprintf("%032x", rand.Int63()))
	c.GetBaseURL(b.email)
	if err := c.Login(b.email, b.pass); err != nil {
		return err
	}
	devs, err := c.DeviceList()
	if err != nil {
		return err
	}
	b.mu.Lock()
	b.cloud = c
	if b.cams == nil {
		b.cams = map[string]*cam{}
	}
	for i, d := range devs {
		id := slug(d.Name)
		if id == "" {
			id = d.UUID
		}
		if k, ok := b.cams[id]; ok {
			k.mu.Lock()
			k.dev = d
			k.mu.Unlock()
			continue
		}
		b.cams[id] = &cam{dev: d, id: id, port: 5000 + 2*i}
		b.order = append(b.order, id)
	}
	names := strings.Join(b.order, ", ")
	b.mu.Unlock()
	fmt.Printf("[bridge] %d camera(s): %s\n", len(devs), names)
	return nil
}

// readers asks MediaMTX whether anyone (Echo, HLS muxer) is reading the path.
func (b *bridge) readers(id string) int {
	resp, err := http.Get(b.mtxAPI + "/v3/paths/get/" + id)
	if err != nil {
		return 0
	}
	defer resp.Body.Close()
	var p struct {
		Ready   bool  `json:"ready"`
		Readers []any `json:"readers"`
	}
	if json.NewDecoder(resp.Body).Decode(&p) != nil {
		return 0
	}
	return len(p.Readers)
}

func (b *bridge) ready(id string) bool {
	resp, err := http.Get(b.mtxAPI + "/v3/paths/get/" + id)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	var p struct {
		Ready bool `json:"ready"`
	}
	return json.NewDecoder(resp.Body).Decode(&p) == nil && p.Ready
}

// tick starts wanted sessions and stops the ones nobody wanted for closeAfter.
func (b *bridge) list() []*cam {
	b.mu.Lock()
	defer b.mu.Unlock()
	out := make([]*cam, 0, len(b.order))
	for _, id := range b.order {
		out = append(out, b.cams[id])
	}
	return out
}

func (b *bridge) get(id string) *cam {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.cams[id]
}

func (b *bridge) tick() {
	for _, k := range b.list() {
		id := k.id
		r := b.readers(id)
		k.mu.Lock()
		want := k.holds > 0 || time.Now().Before(k.leaseTill) || r > 0
		switch {
		case want && k.stop == nil:
			k.stop = make(chan struct{})
			go b.run(k, k.stop)
		case want:
			k.idleSince = time.Time{}
		case k.stop != nil && k.idleSince.IsZero():
			k.idleSince = time.Now()
		case k.stop != nil && time.Since(k.idleSince) > closeAfter:
			fmt.Printf("[%s] nobody watching: stopping\n", id)
			close(k.stop)
			k.stop, k.idleSince = nil, time.Time{}
		}
		k.mu.Unlock()
	}
}

func (b *bridge) run(k *cam, stop chan struct{}) {
	fmt.Printf("[%s] starting session\n", k.id)
	for {
		err := b.session(k, stop)
		select {
		case <-stop:
			return
		default:
		}
		fmt.Printf("[%s] session ended: %v (retry in 5s)\n", k.id, err)
		if err != nil && strings.Contains(err.Error(), "code=") {
			if lerr := b.login(); lerr != nil {
				fmt.Printf("[bridge] re-login failed: %v\n", lerr)
			}
		}
		select {
		case <-stop:
			return
		case <-time.After(5 * time.Second):
		}
	}
}

func (b *bridge) session(k *cam, stop chan struct{}) error {
	b.mu.Lock()
	c := b.cloud
	b.mu.Unlock()
	k.mu.Lock()
	dev := k.dev
	k.mu.Unlock()
	vc, err := c.VideoCall(dev.UUID)
	if err != nil {
		return fmt.Errorf("videocall: %w", err)
	}
	sig, err := Connect(c.wsURL, c.apiToken, c.uid, fmt.Sprintf("%032x", rand.Int63()))
	if err != nil {
		return fmt.Errorf("ws: %w", err)
	}
	defer sig.conn.Close()
	callID := strconv.FormatInt(1000000000000000+rand.Int63n(999999999999999), 10)
	// model goes into the signaling messages (device_model): must be the Osaio type, not our id
	v, err := NewViewer(sig, vc, dev.UUID, dev.Type, callID, b.ffmpeg, b.rtspBase+"/"+k.id, k.port)
	if err != nil {
		return fmt.Errorf("viewer: %w", err)
	}
	defer func() { v.pc.Close(); v.stopFFmpeg() }()
	sig.onMsg = v.onMessage
	if err := v.Start(); err != nil {
		return fmt.Errorf("start: %w", err)
	}
	t := time.NewTicker(20 * time.Second)
	defer t.Stop()
	for {
		select {
		case <-stop:
			return nil
		case <-t.C:
			sig.send(cmdSwitch, map[string]any{"SessionId": vc.SessionID, "Action": 0, "Quality": 2, "Timestamp": 0, "call_id": callID})
			if st := v.pc.ConnectionState().String(); st == "failed" || st == "closed" || st == "disconnected" {
				return fmt.Errorf("connection %s", st)
			}
		}
	}
}

func grabJPEG(ctx context.Context, ffmpeg, url string) ([]byte, error) {
	// -skip_frame nokey: decode only an IDR (GOP ~2 s), otherwise the first frame is grey
	out, err := exec.CommandContext(ctx, ffmpeg, "-hide_banner", "-loglevel", "error",
		"-rtsp_transport", "tcp", "-skip_frame", "nokey", "-i", url,
		"-an", "-frames:v", "1", "-vf", "scale=960:-2", "-q:v", "5", "-f", "image2", "-c:v", "mjpeg", "pipe:1").Output()
	if err != nil {
		return nil, err
	}
	if len(out) < 100 || out[0] != 0xFF || out[1] != 0xD8 {
		return nil, fmt.Errorf("no jpeg")
	}
	return out, nil
}

// snapshot returns a fresh-enough JPEG, starting the camera if needed. ok=false: not ready yet.
func (b *bridge) snapshot(k *cam) ([]byte, bool) {
	k.mu.Lock()
	k.leaseTill = time.Now().Add(snapLease)
	starting := k.stop == nil
	if starting {
		k.stop = make(chan struct{})
		go b.run(k, k.stop)
	}
	if k.snap != nil && time.Since(k.snapAt) < snapFresh {
		s := k.snap
		k.mu.Unlock()
		return s, true
	}
	busy := k.snapBusy
	if busy == nil && !starting && b.ready(k.id) {
		busy = make(chan struct{})
		k.snapBusy = busy
		go func() {
			ctx, cancel := context.WithTimeout(context.Background(), 6*time.Second)
			j, err := grabJPEG(ctx, b.ffmpeg, b.rtspBase+"/"+k.id)
			cancel()
			k.mu.Lock()
			if err == nil {
				k.snap, k.snapAt = j, time.Now()
			}
			k.snapBusy = nil
			k.mu.Unlock()
			close(busy)
		}()
	}
	last, lastAt := k.snap, k.snapAt
	k.mu.Unlock()
	if last != nil && time.Since(lastAt) < time.Minute {
		return last, true // previous picture while a new one is taken
	}
	if busy != nil {
		select {
		case <-busy:
		case <-time.After(3500 * time.Millisecond):
		}
		k.mu.Lock()
		s := k.snap
		k.mu.Unlock()
		return s, s != nil
	}
	return nil, false
}

func (b *bridge) handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/status", func(w http.ResponseWriter, r *http.Request) {
		var out []map[string]any
		for _, k := range b.list() {
			k.mu.Lock()
			out = append(out, map[string]any{"id": k.id, "name": k.dev.Name, "online": k.dev.Online != 0, "running": k.stop != nil})
			k.mu.Unlock()
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"cameras": out})
	})
	// MediaMTX runOnDemand: `wget -O /dev/null .../hold/<id>` stays connected while readers exist.
	mux.HandleFunc("/hold/", func(w http.ResponseWriter, r *http.Request) {
		k := b.get(strings.TrimPrefix(r.URL.Path, "/hold/"))
		if k == nil {
			http.NotFound(w, r)
			return
		}
		k.mu.Lock()
		k.holds++
		k.mu.Unlock()
		defer func() { k.mu.Lock(); k.holds--; k.mu.Unlock() }()
		b.tick()
		fl, _ := w.(http.Flusher)
		t := time.NewTicker(5 * time.Second)
		defer t.Stop()
		for {
			select {
			case <-r.Context().Done():
				return
			case <-t.C:
				w.Write([]byte("."))
				if fl != nil {
					fl.Flush()
				}
			}
		}
	})
	mux.HandleFunc("/snapshot/", func(w http.ResponseWriter, r *http.Request) {
		k := b.get(strings.TrimSuffix(strings.TrimPrefix(r.URL.Path, "/snapshot/"), ".jpg"))
		if k == nil {
			http.NotFound(w, r)
			return
		}
		j, ok := b.snapshot(k)
		if !ok {
			w.Header().Set("Retry-After", "2")
			http.Error(w, "starting", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "image/jpeg")
		w.Header().Set("Cache-Control", "no-store")
		w.Write(j)
	})
	return mux
}

func main() {
	listen := flag.String("listen", "127.0.0.1:8601", "control API (loopback only)")
	flag.Parse()
	b := &bridge{
		email: os.Getenv("OSAIO_EMAIL"), pass: os.Getenv("OSAIO_PASSWORD"),
		country: envOr("", "OSAIO_COUNTRY"), ffmpeg: "ffmpeg",
		rtspBase: envOr("", "OSAIO_RTSP_BASE"), mtxAPI: envOr("", "MEDIAMTX_API"),
	}
	if b.country == "" {
		b.country = "39"
	}
	if b.rtspBase == "" {
		b.rtspBase = "rtsp://127.0.0.1:8554"
	}
	if b.mtxAPI == "" {
		b.mtxAPI = "http://127.0.0.1:9997"
	}
	if b.email == "" || b.pass == "" {
		fmt.Println("missing OSAIO_EMAIL/OSAIO_PASSWORD")
		os.Exit(1)
	}
	if err := b.login(); err != nil {
		fmt.Println("login failed:", err)
		if strings.Contains(err.Error(), "code=") {
			os.Exit(0) // Osaio refused the login: stay down (restart: on-failure), never hammer it
		}
		time.Sleep(time.Minute) // network/cloud trouble: let Docker restart us, at most once a minute
		os.Exit(1)
	}
	go func() {
		for range time.Tick(3 * time.Second) {
			b.tick()
		}
	}()
	srv := &http.Server{Addr: *listen, Handler: b.handler(), ReadHeaderTimeout: 5 * time.Second}
	go func() {
		if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			fmt.Println("listen:", err)
			os.Exit(1)
		}
	}()
	fmt.Printf("[bridge] control API on %s; sessions start on demand\n", *listen)
	ch := make(chan os.Signal, 1)
	signal.Notify(ch, syscall.SIGINT, syscall.SIGTERM)
	<-ch
}
