#!/bin/sh
# Alertmanager reads no environment variables, so this writes its configuration from them (ADR-45).
# Mail goes out through the same SMTP relay as the app's own mail.
set -eu
config=/tmp/alertmanager.yml
quote() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/''/g")"; } # a YAML string, whatever is in it

if [ -n "${ALERT_EMAIL:-}" ] && [ -n "${SMTP_HOST:-}" ]; then
    cat > "$config" <<EOF
global:
  smtp_smarthost: $(quote "$SMTP_HOST:${SMTP_PORT:-587}")
  smtp_from: $(quote "${MAIL_FROM:-$ALERT_EMAIL}")
  smtp_auth_username: $(quote "${SMTP_USERNAME:-}")
  smtp_auth_password: $(quote "${SMTP_PASSWORD:-}")
receivers:
  - name: people
    email_configs:
      - to: $(quote "$ALERT_EMAIL")
        send_resolved: true
EOF
else
    echo "alertmanager: ALERT_EMAIL or SMTP_HOST is empty; alerts show in Grafana and are mailed to nobody" >&2
    printf 'receivers:\n  - name: people\n' > "$config"
fi
cat >> "$config" <<'EOF'
route:
  receiver: people
  group_by: [alertname]
  group_wait: 1m
  group_interval: 10m
  repeat_interval: 12h
# When the API does not answer, everything read through it is unknown: one message is enough.
inhibit_rules:
  - source_matchers: [alertname="ApiDown"]
    target_matchers: [job="api"]
EOF
[ "${1:-}" = "--print" ] && exec cat "$config"
exec /bin/alertmanager --config.file="$config" --storage.path=/alertmanager
