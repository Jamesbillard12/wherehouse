#!/bin/sh
set -eu

useradd --system --no-create-home --shell /usr/sbin/nologin wherehouse-printers
# Split Get-Devices out of the package's administration rule. Only this
# operation accepts the discovery user, via local Unix peer authentication.
config=/etc/cups/cupsd.conf
admin_rule='^  <Limit CUPS-Add-Modify-Printer .* CUPS-Get-Devices>$'
grep -q "$admin_rule" "$config"
sed -i -e "/$admin_rule/i\
  <Limit CUPS-Get-Devices>\n    AuthType Default\n    Require user @SYSTEM wherehouse-printers\n    Order deny,allow\n  </Limit>" \
  -e "/$admin_rule/s/ CUPS-Get-Devices>/>/" "$config"
/usr/sbin/cupsd -t
