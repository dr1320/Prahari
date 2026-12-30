package handler

import (
	"net/http"
	"strings"
	"testing"
)

func TestEnrichIOCReturns400ForUnsupportedIOCType(t *testing.T) {
	h := New(realEnricher(), nil)

	rec := post(h, console(tenantA), map[string]any{
		"ioc_type": "cve",
		"value":    "CVE-2025-21042",
	})
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("EnrichIOC with unsupported ioc_type answered %d (%s), want 400", rec.Code, rec.Body.String())
	}
	if !strings.Contains(strings.ToLower(rec.Body.String()), "unsupported") {
		t.Errorf("400 response should explain why: %s", rec.Body.String())
	}
}
