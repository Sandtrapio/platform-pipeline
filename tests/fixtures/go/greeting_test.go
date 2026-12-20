package fixture

import "testing"

func TestGreeting(t *testing.T) {
	if got, want := Greeting("pipeline"), "Hello, pipeline!"; got != want {
		t.Errorf("Greeting() = %q, want %q", got, want)
	}
}
