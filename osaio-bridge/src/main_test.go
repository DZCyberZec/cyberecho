package main

import "testing"

func TestSlug(t *testing.T) {
	for in, want := range map[string]string{"Ingresso": "ingresso", "Retro": "retro", "Porta Garage": "porta_garage", " Già!": "gi"} {
		if got := slug(in); got != want {
			t.Errorf("slug(%q)=%q want %q", in, got, want)
		}
	}
}
