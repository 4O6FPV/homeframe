/**
 * Whether this screen has the guests' Wi-Fi card (backend moments/guest.py):
 * a Guest screen, with the house's guest Wi-Fi set, says so in hello
 * (`access.wifi`). The card itself is read when opened (GET /api/moments/wifi).
 */

let wifi = false;

/** From hello's `access` (absent: no card). */
export function setWifiCard(access) {
  wifi = access?.wifi === true;
}

export function hasWifiCard() {
  return wifi;
}
