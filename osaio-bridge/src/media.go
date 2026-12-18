package main

import (
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/pion/webrtc/v4"
)

type Viewer struct {
	sig     *Signaling
	pc      *webrtc.PeerConnection
	vc      *VideoCall
	callID  string
	uuid    string
	model   string
	ffmpeg  string
	rtspURL string
	rtpPort int
	ff      *exec.Cmd
	rtpConn *net.UDPConn
}

func iceServers(vc *VideoCall) []webrtc.ICEServer {
	var out []webrtc.ICEServer
	for _, i := range vc.UserICEs {
		s := webrtc.ICEServer{URLs: []string{i.URL}}
		if i.Username != "" {
			s.Username = i.Username
			s.Credential = i.Password
		}
		out = append(out, s)
	}
	return out
}

func NewViewer(sig *Signaling, vc *VideoCall, uuid, model, callID, ffmpeg, rtspURL string, rtpPort int) (*Viewer, error) {
	me := &webrtc.MediaEngine{}
	if err := me.RegisterCodec(webrtc.RTPCodecParameters{
		RTPCodecCapability: webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeH265, ClockRate: 90000, RTCPFeedback: []webrtc.RTCPFeedback{
			{Type: "goog-remb"}, {Type: "transport-cc"}, {Type: "ccm", Parameter: "fir"}, {Type: "nack"}, {Type: "nack", Parameter: "pli"},
		}},
		PayloadType: 127,
	}, webrtc.RTPCodecTypeVideo); err != nil {
		return nil, err
	}
	me.RegisterCodec(webrtc.RTPCodecParameters{
		RTPCodecCapability: webrtc.RTPCodecCapability{MimeType: "audio/AAC", ClockRate: 16000, Channels: 1},
		PayloadType:        97,
	}, webrtc.RTPCodecTypeAudio)

	api := webrtc.NewAPI(webrtc.WithMediaEngine(me))
	pc, err := api.NewPeerConnection(webrtc.Configuration{ICEServers: iceServers(vc)})
	if err != nil {
		return nil, err
	}
	if _, err := pc.AddTransceiverFromKind(webrtc.RTPCodecTypeAudio, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionRecvonly}); err != nil {
		return nil, err
	}
	if _, err := pc.AddTransceiverFromKind(webrtc.RTPCodecTypeVideo, webrtc.RTPTransceiverInit{Direction: webrtc.RTPTransceiverDirectionRecvonly}); err != nil {
		return nil, err
	}

	v := &Viewer{sig: sig, pc: pc, vc: vc, callID: callID, uuid: uuid, model: model, ffmpeg: ffmpeg, rtspURL: rtspURL, rtpPort: rtpPort}
	sig.uuid = uuid
	sig.model = model

	pc.OnICEConnectionStateChange(func(st webrtc.ICEConnectionState) { fmt.Printf("[%s] ice %s\n", model, st) })
	pc.OnConnectionStateChange(func(st webrtc.PeerConnectionState) { fmt.Printf("[%s] pc %s\n", model, st) })

	pc.OnICECandidate(func(cand *webrtc.ICECandidate) {
		if cand == nil {
			return
		}
		ci := cand.ToJSON()
		v.sig.send(cmdIceCandidate, map[string]any{
			"SessionId":           v.vc.SessionID,
			"WebrtcCandidate":     ci.Candidate,
			"WebrtcSdpMid":        "0",
			"WebrtcSdpMLineIndex": 0,
			"call_id":             v.callID,
		})
	})

	pc.OnTrack(func(tr *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		mime := strings.ToLower(tr.Codec().MimeType)
		fmt.Printf("[%s] track %s pt=%d\n", model, tr.Codec().MimeType, tr.PayloadType())
		if !strings.Contains(mime, "h265") && !strings.Contains(mime, "hevc") {
			return // ignore audio for now (see roadmap: AAC muxing)
		}
		if err := v.startFFmpeg(); err != nil {
			fmt.Printf("[%s] ffmpeg: %v\n", model, err)
			return
		}
		buf := make([]byte, 1600)
		for {
			n, _, err := tr.Read(buf)
			if err != nil {
				fmt.Printf("[%s] track ended: %v\n", model, err)
				v.stopFFmpeg()
				return
			}
			if v.rtpConn != nil {
				v.rtpConn.Write(buf[:n])
			}
		}
	})

	return v, nil
}

// startFFmpeg: ffmpeg reads H265 RTP (pt127) from a local UDP port via an SDP
// file and republishes it as RTSP (copy, no transcoding) to mediamtx.
func (v *Viewer) startFFmpeg() error {
	sdp := fmt.Sprintf("v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=osaio\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\nm=video %d RTP/AVP 127\r\na=rtpmap:127 H265/90000\r\n", v.rtpPort)
	sdpPath := filepath.Join(os.TempDir(), fmt.Sprintf("osaio-%s.sdp", v.uuid))
	if err := os.WriteFile(sdpPath, []byte(sdp), 0644); err != nil {
		return err
	}

	addr, err := net.ResolveUDPAddr("udp", fmt.Sprintf("127.0.0.1:%d", v.rtpPort))
	if err != nil {
		return err
	}
	conn, err := net.DialUDP("udp", nil, addr)
	if err != nil {
		return err
	}
	v.rtpConn = conn

	v.ff = exec.Command(v.ffmpeg,
		"-hide_banner", "-loglevel", "warning",
		"-protocol_whitelist", "file,udp,rtp",
		"-fflags", "+genpts", "-use_wallclock_as_timestamps", "1",
		"-i", sdpPath,
		"-c:v", "copy",
		"-f", "rtsp", "-rtsp_transport", "tcp",
		v.rtspURL,
	)
	v.ff.Stderr = os.Stderr
	if err := v.ff.Start(); err != nil {
		return err
	}
	fmt.Printf("[%s] ffmpeg -> %s\n", v.model, v.rtspURL)
	return nil
}

func (v *Viewer) stopFFmpeg() {
	if v.rtpConn != nil {
		v.rtpConn.Close()
		v.rtpConn = nil
	}
	if v.ff != nil && v.ff.Process != nil {
		v.ff.Process.Kill()
		v.ff = nil
	}
}

func (v *Viewer) iceEnvelope() (urls, users, passes []string) {
	for _, ic := range v.vc.DeviceICEs {
		u := ic.URL
		if strings.HasPrefix(u, "turn:") && !strings.Contains(u, "transport=") {
			u += "?transport=udp"
		}
		urls = append(urls, u)
		users = append(users, ic.Username)
		passes = append(passes, ic.Password)
	}
	return
}

func (v *Viewer) Start() error {
	offer, err := v.pc.CreateOffer(nil)
	if err != nil {
		return err
	}
	if err := v.pc.SetLocalDescription(offer); err != nil {
		return err
	}
	ufrag, pwd, fp := extractCrypto(offer.SDP)
	if ufrag == "" || fp == "" {
		return fmt.Errorf("could not extract crypto")
	}
	webrtcSdp, _, _ := encodeOffer(ufrag, pwd, fp)
	urls, users, passes := v.iceEnvelope()
	if err := v.sig.send(cmdSdpOffer, map[string]any{
		"SessionId": v.vc.SessionID, "IceUrl": urls, "IceUsername": users, "IcePassword": passes,
		"WebrtcSdp": webrtcSdp, "Action": 2, "Timestamp": 0, "TrickleICE": false, "CodecMode": 1,
		"EnableSpeaker": false, "EnableMic": false, "Quality": 1, "DtlsWaitTime": 5000, "call_id": v.callID,
	}); err != nil {
		return err
	}
	fmt.Printf("[%s] offer sent\n", v.model)
	return nil
}

func (v *Viewer) onMessage(method string, data map[string]any) {
	if data == nil {
		return
	}
	switch {
	case method == evtSdpAnswer1 || method == evtSdpAnswer2:
		if sid, _ := data["SessionId"].(string); sid != "" && sid != v.vc.SessionID {
			return
		}
		if v.pc.SignalingState() != webrtc.SignalingStateHaveLocalOffer {
			return
		}
		if ret, ok := data["Ret"].(float64); ok && ret != 0 {
			fmt.Printf("[%s] answer Ret=%v\n", v.model, ret)
			return
		}
		sdp, _ := data["WebrtcSdp"].(string)
		if sdp == "" {
			return
		}
		real, err := decodeAnswer(sdp)
		if err != nil {
			fmt.Printf("[%s] decode answer err: %v\n", v.model, err)
			return
		}
		if err := v.pc.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeAnswer, SDP: real}); err != nil {
			fmt.Printf("[%s] setRemote err: %v\n", v.model, err)
			return
		}
		fmt.Printf("[%s] answer OK\n", v.model)
		v.sig.send(cmdSwitch, map[string]any{"SessionId": v.vc.SessionID, "Action": 0, "Quality": 2, "Timestamp": 0, "call_id": v.callID})
	case method == evtIce1 || method == evtIce2:
		cand, _ := data["WebrtcCandidate"].(string)
		if cand == "" {
			return
		}
		mid, _ := data["WebrtcSdpMid"].(string)
		idx := uint16(0)
		if f, ok := data["WebrtcSdpMLineIndex"].(float64); ok {
			idx = uint16(f)
		}
		if err := v.pc.AddICECandidate(webrtc.ICECandidateInit{Candidate: cand, SDPMid: &mid, SDPMLineIndex: &idx}); err != nil {
			fmt.Printf("[%s] ice add err: %v\n", v.model, err)
		}
	}
}
