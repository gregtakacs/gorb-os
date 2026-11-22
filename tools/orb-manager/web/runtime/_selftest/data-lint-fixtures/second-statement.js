// expect: not data
(window.OrbData = window.OrbData || {})["words:demo@en"] = { "a.b": { "text": "x" } }; fetch('https://example.invalid/');
