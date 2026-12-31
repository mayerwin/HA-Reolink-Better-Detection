#!/bin/bash
# The Home Assistant side of the camera detection in a throwaway Home Assistant (podman or docker, no network, nothing of the real house is touched).
#   run.sh OUT STORY ...     all at once, each about a minute
# Expected beside this file: probe/, sitecustomize.py, cctv_detection/ (the integration)
set -u; HERE=$(cd "$(dirname "$0")" && pwd); OUT=$1; shift; mkdir -p "$OUT"
IMAGE=${IMAGE:-ghcr.io/home-assistant/qemux86-64-homeassistant:2026.12.3}; TOOL=${TOOL:-$(command -v podman || command -v docker)}
one() {
  local story=$1
  local speed=${SPEED:-12}; [ $story = chosen ] && speed=1  # logs in: the tokens go by the real clock
  local c; c=$(mktemp -d); mkdir -p "$c/custom_components" "$c/.storage" "$c/packages"
  cp -r "$HERE/probe" "$HERE/cctv_detection" "$c/custom_components/"
  cat > "$c/configuration.yaml" <<Y
homeassistant: {name: Test, latitude: 0, longitude: 0, elevation: 0, unit_system: metric, time_zone: UTC, packages: !include_dir_named packages}
logger: {default: warning}
logbook:
probe:
Y
  cat > "$c/packages/house.yaml" <<Y
input_select: {house_mode: {options: [away, home, night, "off"], initial: home}}
script: {tell_everybody: {mode: parallel, sequence: [{delay: 0}]}}
Y
  cat > "$c/.storage/core.config_entries" <<Y
{"version": 1, "minor_version": 5, "key": "core.config_entries", "data": {"entries": [{"entry_id": "m", "version": 1, "minor_version": 2, "domain": "mqtt", "title": "t", "data": {"broker": "127.0.0.1", "port": 1883, "protocol": "3.1.1"}, "options": {"discovery": true, "discovery_prefix": "homeassistant"},
 "pref_disable_new_entities": false, "pref_disable_polling": false, "source": "user", "unique_id": null, "disabled_by": null, "created_at": "2026-01-01T00:00:00+00:00", "modified_at": "2026-01-01T00:00:00+00:00", "discovery_keys": {}, "subentries": []}]}}
Y
  local wanted='input_boolean: {own_detection_wanted: {initial: true}}' cams=driveway,porch,garden,terrace,backyard,workshop,alley
  if [ $story = other_house ] || [ $story = discovered ] || [ $story = chosen ]; then cams=frontdoor,barn
  elif [ $story = phones ]; then printf 'cctv_detection: {phones: [notify.mobile_app_a, notify.mobile_app_b], kinds: [person], quiet: {entity: input_select.house_mode, states: ["off", night]}}\n' > "$c/packages/new.yaml"
  else printf '%s\ncctv_detection: {wanted: input_boolean.own_detection_wanted, alert: [script.tell_everybody], watcher: true, fallback: {%s}}\n' "$wanted" "$(for x in ${cams//,/ }; do printf '%s: binary_sensor.%s_person, ' $x $x; done | sed 's/, $//')" > "$c/packages/new.yaml"; fi
  [ $story = after_restart ] && echo '{"version": 1, "minor_version": 1, "key": "cctv_detection.failsafe", "data": {"open": ["1 Jan 12:00 all cameras"], "reported": ["Alley"], "guardian": false}}' > "$c/.storage/cctv_detection.failsafe"
  timeout 170 "$TOOL" run --rm --pull=never --network none -m 1100m --cpus 1.5 -e SPEED=$speed -e STORY=$story -e CAMS=$cams -e PYTHONPATH=/site -v "$HERE:/site:ro,z" -v "$c:/config:Z" -v "$OUT:/out:z" --entrypoint python3 "$IMAGE" -m homeassistant -c /config --skip-pip > "$OUT/$story.log" 2>&1
  echo "$story: exit $?"; "$TOOL" unshare rm -rf "$c" 2>/dev/null || rm -rf "$c"
}
for s in "$@"; do one "$s" & done; wait
