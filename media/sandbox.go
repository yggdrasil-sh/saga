package main

import (
	"fmt"
	"net"
	"net/netip"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Sandbox-Modus (Bugs-DB 2915, wie saga/sandbox.py): SAGA_SANDBOX=1 - saga-media baut keine Verbindungen nach aussen auf.
//
// Eigene Verbindungen von saga-media: Python (127.0.0.1/Unix-Socket, immer erlaubt) und die bereichsweisen Downloads
// grosser Foederations-Anhaenge (fed.go) - die gehen nur an Loopback oder SAGA_SANDBOX_ALLOW (host:port, [ipv6]:port,
// port = Zahl oder *); Python plant sie im Sandbox-Modus ohnehin nicht. Der eingebaute Gjallarhorn-Knoten (eigener
// Prozess, Go) baut selbst Verbindungen auf (ACME, Kaskade, TURN, Update), die keine Python-Sperre erfasst: er startet
// im Sandbox-Modus nicht - ausser mit SAGA_SANDBOX_HORN=1 (nur in isolierten Netzen, z. B. den Test-Namensraeumen).
// SAGA_SANDBOX/SAGA_SANDBOX_HORN: leer oder 0 = aus, 1 = an, alles andere bricht den Start ab (wie in Python).

type sandboxCfg struct {
	on    bool
	horn  bool
	ips   map[netip.Addr]map[int]bool // Port 0 = jeder
	names map[string]map[int]bool
	list  []string
}

var sandbox sandboxCfg

func sandboxFlag(name string) (bool, error) {
	switch v := strings.TrimSpace(os.Getenv(name)); v {
	case "", "0":
		return false, nil
	case "1":
		return true, nil
	default:
		return false, fmt.Errorf("%s=%q ist ungueltig - erlaubt sind 1 (an) oder 0/leer (aus)", name, os.Getenv(name))
	}
}

func loadSandbox() (sandboxCfg, error) {
	s := sandboxCfg{ips: map[netip.Addr]map[int]bool{}, names: map[string]map[int]bool{}}
	var err error
	if s.on, err = sandboxFlag("SAGA_SANDBOX"); err != nil {
		return s, err
	}
	if s.horn, err = sandboxFlag("SAGA_SANDBOX_HORN"); err != nil {
		return s, err
	}
	for _, part := range strings.Split(os.Getenv("SAGA_SANDBOX_ALLOW"), ",") {
		e := strings.TrimSpace(part)
		if e == "" {
			continue
		}
		host, port, err := net.SplitHostPort(e)
		host = strings.TrimSuffix(strings.ToLower(host), ".")
		p := 0
		if err == nil && port != "*" {
			n, perr := strconv.Atoi(port)
			if perr != nil || n < 1 || n > 65535 {
				err = fmt.Errorf("port")
			}
			p = n
		}
		if err != nil || host == "" {
			return s, fmt.Errorf("SAGA_SANDBOX_ALLOW: Eintrag %q ungueltig - erwartet host:port oder [ipv6]:port", e)
		}
		if a, aerr := netip.ParseAddr(host); aerr == nil {
			a = a.Unmap().WithZone("")
			if s.ips[a] == nil {
				s.ips[a] = map[int]bool{}
			}
			s.ips[a][p] = true
		} else {
			if s.names[host] == nil {
				s.names[host] = map[int]bool{}
			}
			s.names[host][p] = true
		}
		s.list = append(s.list, e)
	}
	return s, nil
}

func portsOK(m map[int]bool, port int) bool {
	return m != nil && (m[0] || m[port])
}

// dialOK: darf saga-media im Sandbox-Modus an addr (host:port) verbinden? Ohne Sandbox immer.
func (s sandboxCfg) dialOK(addr string) bool {
	if !s.on {
		return true
	}
	host, port, err := net.SplitHostPort(addr)
	if err != nil {
		return false
	}
	p, err := strconv.Atoi(port)
	if err != nil {
		return false
	}
	host = strings.TrimSuffix(strings.ToLower(host), ".")
	if a, err := netip.ParseAddr(host); err == nil {
		a = a.Unmap().WithZone("")
		return a.IsLoopback() || a.IsUnspecified() || portsOK(s.ips[a], p)
	}
	if host == "localhost" || strings.HasSuffix(host, ".localhost") {
		return true
	}
	return portsOK(s.names[host], p)
}

var sandboxLog = struct {
	sync.Mutex
	seen map[string]time.Time
}{seen: map[string]time.Time{}}

// sandboxNote: gesperrte Verbindung ins Log (hoechstens einmal je Minute und Ziel, ohne Pfade oder Inhalte).
func sandboxNote(what, addr string) {
	sandboxLog.Lock()
	defer sandboxLog.Unlock()
	k := what + "|" + addr
	if t, ok := sandboxLog.seen[k]; ok && time.Since(t) < time.Minute {
		return
	}
	if len(sandboxLog.seen) > 1000 {
		sandboxLog.seen = map[string]time.Time{}
	}
	sandboxLog.seen[k] = time.Now()
	logf("sandbox: gesperrt %s %s (saga-media)", what, addr)
}
