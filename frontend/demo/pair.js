/*
 * A new screen in the demo (docs/DEMO.md, "In-browser demo", "Add a screen"):
 * the server's own pairing page (backend pages/pair.*), on the demo's server.
 * It asks for a code and waits for the admin beside it to type it; the code
 * and the claim go between the two frames through shim/shared.js.
 */
import './shim/install.js';
import '../../backend/homeframe/pages/auth.css';
import '../../backend/homeframe/pages/pair.css';
import '../../backend/homeframe/pages/pair.js';
