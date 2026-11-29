package airelease

import (
	"encoding/json"
	"os"
	"regexp"
	"strings"
	"testing"
)

// SSM's parser rejects counted repeats above 1000, unlike Python's re module.
func TestInstalledDocumentPattern(t *testing.T) {
	raw, err := os.ReadFile("ssm-document.json")
	if err != nil { t.Fatal(err) }
	var doc struct { Parameters map[string]struct {
		Pattern string `json:"allowedPattern"`
		Interpolation string `json:"interpolationType"`
	} `json:"parameters"` }
	if err := json.Unmarshal(raw, &doc); err != nil { t.Fatal(err) }
	p := doc.Parameters["Manifest"]
	if p.Interpolation != "ENV_VAR" { t.Fatal("unsafe interpolation") }
	r, err := regexp.Compile(p.Pattern)
	if err != nil { t.Fatal(err) }
	for n := 0; n <= 8002; n++ {
		for padding := 0; padding <= 3; padding++ {
			value := strings.Repeat("A", n) + strings.Repeat("=", padding)
			if r.MatchString(value) != (n >= 1 && n <= 8000 && padding <= 2) {
				t.Fatalf("incorrect length or padding: %d %d", n, padding)
			}
		}
	}
	for _, value := range []string{"A;id", "A\n", "A==\n", "A$()", "A\x00", "AA-A", "AA_A"} {
		if r.MatchString(value) { t.Fatalf("unsafe payload accepted: %q", value) }
	}
}
