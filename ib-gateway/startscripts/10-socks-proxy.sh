#!/bin/bash
# gnzsnz START_SCRIPT — runs before Xvfb/IBC.
#
# Route IB Gateway's connection to IB through a SOCKS proxy. Needed on hosts
# whose network blocks IB's data endpoints (IB Gateway opens raw sockets to
# *.ibllc.com on ports 4000/4001; IB only supports SOCKS proxies, not HTTP).
#
# No-op unless SOCKS_PROXY_HOST is set (then this file does nothing and the
# gateway connects directly, exactly as without this script).
#
# IBC's ibcstart.sh deliberately strips every "-D" line out of *.vmoptions,
# so -DsocksProxyHost has to be appended to its java_vm_options directly.
set -e

IBCSTART=/home/ibgateway/ibc/scripts/ibcstart.sh

if [ -z "${SOCKS_PROXY_HOST:-}" ]; then
	echo "> socks-proxy: SOCKS_PROXY_HOST unset — IB Gateway connects to IB directly"
	exit 0
fi
PORT="${SOCKS_PROXY_PORT:-7891}"

chmod u+w "$IBCSTART"
awk -v gw="$SOCKS_PROXY_HOST" -v port="$PORT" '
	/-DsocksProxyHost=/ { next }                          # drop any prior injection (idempotent)
	{ print }
	/^java_vm_options=\$\{vm_options\[\*\]\}$/ {
		print "java_vm_options=\"$java_vm_options -DsocksProxyHost=" gw \
		      " -DsocksProxyPort=" port " -DsocksNonProxyHosts=localhost|127.0.0.1\""
	}
' "$IBCSTART" > "$IBCSTART.tmp" && mv "$IBCSTART.tmp" "$IBCSTART"
chmod +x "$IBCSTART"
echo "> socks-proxy: IB Gateway -> socks5://${SOCKS_PROXY_HOST}:${PORT}"
