package main

import "testing"

// 2915: Sandbox-Modus - Schalter streng (nur 1/0/leer), Erlaubnisliste, Loopback immer erlaubt.
func TestSandboxConfig(t *testing.T) {
	for _, v := range []string{"true", "yes", "on", "2", " x"} {
		t.Setenv("SAGA_SANDBOX", v)
		if _, err := loadSandbox(); err == nil {
			t.Fatalf("SAGA_SANDBOX=%q muss den Start abbrechen", v)
		}
	}
	t.Setenv("SAGA_SANDBOX", "0")
	s, err := loadSandbox()
	if err != nil || s.on || !s.dialOK("192.0.2.1:443") {
		t.Fatalf("aus: %v %+v", err, s)
	}
	t.Setenv("SAGA_SANDBOX", "1")
	t.Setenv("SAGA_SANDBOX_ALLOW", "nur-name")
	if _, err := loadSandbox(); err == nil {
		t.Fatal("Eintrag ohne Port muss abgelehnt werden")
	}
	t.Setenv("SAGA_SANDBOX_HORN", "ja")
	t.Setenv("SAGA_SANDBOX_ALLOW", "")
	if _, err := loadSandbox(); err == nil {
		t.Fatal("SAGA_SANDBOX_HORN=ja muss abgelehnt werden")
	}
	t.Setenv("SAGA_SANDBOX_HORN", "")
	t.Setenv("SAGA_SANDBOX_ALLOW", "embed.test:11434, 10.0.0.7:*, [2001:db8::5]:443")
	s, err = loadSandbox()
	if err != nil || !s.on || s.horn {
		t.Fatalf("an: %v %+v", err, s)
	}
	cases := map[string]bool{
		"127.0.0.1:9": true, "[::1]:80": true, "localhost:5": true, "[::ffff:127.0.0.1]:1": true,
		"embed.test:11434": true, "embed.test:80": false, "10.0.0.7:1": true, "10.0.0.8:1": false,
		"[2001:db8::5]:443": true, "[2001:db8::5]:80": false, "192.0.2.1:443": false, "partner.example:443": false, "kaputt": false,
	}
	for a, want := range cases {
		if got := s.dialOK(a); got != want {
			t.Errorf("dialOK(%q) = %v, erwartet %v", a, got, want)
		}
	}
}
