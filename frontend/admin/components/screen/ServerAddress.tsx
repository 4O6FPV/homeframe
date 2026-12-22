/**
 * "This Homeframe's address", for a new screen that asks for it.
 *
 * A screen from an image looks for Homeframe by itself. On another part of
 * the network (another Wi-Fi network, a VLAN) it may not find it, and then it
 * asks for the address: this is the one to type, as screens reach this server
 * (lib/serverOrigin.ts; never Home Assistant's ingress address).
 */

import { useServerOrigin } from '../../lib/serverOrigin';
import { sentence } from '../../lib/sentence';

/** What to type on the screen: `192.0.2.20:8080`, or the whole address when it is https. */
export function typedAddress(origin: string): string {
  return origin.replace(/^http:\/\//, '').replace(/\/+$/, '');
}

export function ServerAddress() {
  const origin = useServerOrigin();
  return (
    <span data-server-address="">
      {sentence('admin.found.thisAddress', { address: <b dir="ltr" className="hda-id">{typedAddress(origin)}</b> })}
    </span>
  );
}
