"""Fully Kiosk Browser devices — Android tablets in the panel fleet (#114).

The Pi fleet's contract is *register, install, done*: the device holds a server
URL and a token, and everything else is served. Fully Kiosk is the Android
equivalent of the screen agent, except it cannot be installed onto by us — it
is driven from outside, over its local REST admin API. So the shape inverts:
instead of the device phoning home with reports and pulling policy, the server
holds the device's address and admin password, pushes the kiosk URL and screen
policy to it, and polls it for health on the same heartbeat cadence the agents
report on. The admin sees one panel list either way.
"""
