package main

import (
	"strings"
	"testing"
)

// Bench integration-9b note: with a RESET card up, the Wi-Fi Update was refused in the orb's
// words ("another question is on the orb's glass") while the same dialog on a cabled orb
// offered "Flash over cable", which would have gone straight through the card: the chip's
// bootloader answers no question. The press now asks the orb first and refuses in the same
// sentence; an orb that cannot be asked (hung, off Wi-Fi) is what the cable is for, so only an
// explicit question:true stops it.
func TestTheCableFlashSaysAQuestionIsOnTheGlass(t *testing.T) {
	app := readWebFile(t, "app.js")
	at := strings.Index(app, `$("#ff-go").onclick = async () => {`)
	if at < 0 {
		t.Fatal("no flash press in app.js")
	}
	press := app[at:]
	press = press[:strings.Index(press, "\n};\n")]
	cable := press[strings.Index(press, "if (current.port) {"):]
	busy, flash := strings.Index(cable, "await ffGlassBusy()"), strings.Index(cable, "await cableFlash(")
	if busy < 0 || flash < 0 || busy > flash {
		t.Fatalf("the cable press must ask the glass (%d) before it flashes (%d)", busy, flash)
	}
	if !strings.Contains(cable[busy:flash], "another question ") ||
		!strings.Contains(cable[busy:flash], "is on the orb's glass") || !strings.Contains(cable[busy:flash], "throw new Error(") {
		t.Error("a question on the glass does not stop the cable press in the Wi-Fi path's words")
	}
	fn := webFn(t, app, "async function ffGlassBusy()")
	for _, want := range []string{"/api/v1/status", "st.question === true", "catch (e) { return false; }"} {
		if !strings.Contains(fn, want) {
			t.Errorf("ffGlassBusy lacks %q", want)
		}
	}
}
