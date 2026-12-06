#!/usr/bin/env bash
# Report the Kerberos ticket state, then run the command passed to the container.
# Tickets are refreshed on the host by auto_auth.sh and shared into the container
# through the mounted cache directory.
set -euo pipefail

cd /app

if [[ -n "${KRB5CCNAME:-}" ]]; then
    echo "entrypoint: using host-synced Kerberos ticket cache at ${KRB5CCNAME}"
    if klist -s; then
        klist
    else
        echo "entrypoint: warning: no valid ticket found; is auto_auth.sh still refreshing it on the host?" >&2
    fi
else
    echo "entrypoint: warning: KRB5CCNAME not set; PyUber queries will fail without a Kerberos ticket" >&2
fi

exec "$@"
