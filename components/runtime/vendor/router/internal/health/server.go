package health

import (
	"encoding/json"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"sync/atomic"

	"codex-persona-router/internal/securefs"
)

type Counts func() (map[string]int64, error)
type Server struct {
	path   string
	ln     net.Listener
	ready  atomic.Bool
	counts Counts
}

func New(path string, counts Counts) *Server { return &Server{path: path, counts: counts} }
func (s *Server) SetReady(v bool)            { s.ready.Store(v) }
func (s *Server) Start() error {
	if err := securefs.EnsurePrivateDir(filepath.Dir(s.path)); err != nil {
		return err
	}
	if info, err := os.Lstat(s.path); err == nil {
		if info.Mode()&os.ModeSocket == 0 {
			return fmt.Errorf("health path occupied")
		}
		if err := os.Remove(s.path); err != nil {
			return err
		}
	} else if !os.IsNotExist(err) {
		return err
	}
	ln, err := net.Listen("unix", s.path)
	if err != nil {
		return err
	}
	if err := os.Chmod(s.path, 0600); err != nil {
		ln.Close()
		return err
	}
	s.ln = ln
	go s.loop()
	return nil
}
func (s *Server) loop() {
	for {
		c, err := s.ln.Accept()
		if err != nil {
			return
		}
		go s.handle(c)
	}
}
func (s *Server) handle(c net.Conn) {
	defer c.Close()
	buf := make([]byte, 32)
	n, _ := c.Read(buf)
	cmd := string(buf[:n])
	reply := map[string]any{"ok": true}
	switch cmd {
	case "healthz\n":
	case "readyz\n":
		reply["ready"] = s.ready.Load()
	case "status\n":
		counts, err := s.counts()
		if err != nil {
			reply = map[string]any{"ok": false}
		} else {
			reply["ready"] = s.ready.Load()
			reply["counts"] = counts
		}
	default:
		reply = map[string]any{"ok": false}
	}
	_ = json.NewEncoder(c).Encode(reply)
}
func (s *Server) Close() error {
	if s.ln == nil {
		return nil
	}
	err := s.ln.Close()
	_ = os.Remove(s.path)
	return err
}
