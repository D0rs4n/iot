#!/bin/sh
# Entrypoint of the mosquitto service (see docker-compose.yml).
#
# Writes the broker's password file and ACL file from environment variables,
# then starts Mosquitto through the image's own entrypoint. Generating the
# files at start-up keeps the credentials out of the repository: they come
# from .env like every other secret.
set -eu

: "${MQTT_PLATFORM_USERNAME:?MQTT_PLATFORM_USERNAME must be set}"
: "${MQTT_PLATFORM_PASSWORD:?MQTT_PLATFORM_PASSWORD must be set}"
: "${MQTT_DEVICE_USERNAME:?MQTT_DEVICE_USERNAME must be set}"
: "${MQTT_DEVICE_PASSWORD:?MQTT_DEVICE_PASSWORD must be set}"

# New files are private to their owner (Mosquitto warns about readable ones).
umask 077

auth_dir=/mosquitto/auth
mkdir -p "$auth_dir"
rm -f "$auth_dir/passwords" "$auth_dir/acl"

# Password file: one line per account with a salted hash, made by mosquitto_passwd.
touch "$auth_dir/passwords"
mosquitto_passwd -b "$auth_dir/passwords" "$MQTT_PLATFORM_USERNAME" "$MQTT_PLATFORM_PASSWORD"
mosquitto_passwd -b "$auth_dir/passwords" "$MQTT_DEVICE_USERNAME" "$MQTT_DEVICE_PASSWORD"

# ACL file: anything not granted here is denied.
cat > "$auth_dir/acl" <<ACL
# The platform's listener reads all IoT traffic. It may also read the broker
# uptime, which the Docker healthcheck subscribes to.
user $MQTT_PLATFORM_USERNAME
topic read iot/#
topic read \$SYS/broker/uptime

# Devices may only publish telemetry. They cannot read anything, so one
# device can never see another device's messages or API key.
user $MQTT_DEVICE_USERNAME
topic write iot/devices/+/telemetry
ACL

# Mosquitto drops root privileges and runs as the "mosquitto" user (uid 1883),
# and it expects its credential files to be private to that user.
chown -R mosquitto:mosquitto "$auth_dir"
chmod 700 "$auth_dir"
chmod 600 "$auth_dir/passwords" "$auth_dir/acl"

exec /docker-entrypoint.sh "$@"
