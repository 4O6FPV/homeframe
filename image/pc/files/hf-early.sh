#!/bin/sh
# preseed/early_command: before the installer's menu starts. Adds our own
# steps to that menu: each /hf/status.d/* file is a dpkg status entry (with
# its place in the menu), and its step is /var/lib/dpkg/info/NAME.postinst
# (build.sh puts both in the initrd). The steps are hf-net.sh's:
# homeframe-net (1750), after the network hardware is found (ethdetect,
# 1700) and before Debian's network setup (netcfg, 1800), and
# homeframe-resolv (1850), straight after netcfg. Each step needs a title
# of its own (debian-installer/NAME/title in hf.templates): the menu finds
# the step to run by its title, so two with one title run the first twice.
debconf-loadtemplate homeframe /hf/hf.templates
for f in /hf/status.d/*; do
  [ -f "$f" ] || continue
  # Entries are separated by one empty line (the file ends with one).
  { cat "$f"; echo; } >> /var/lib/dpkg/status
done
exit 0
