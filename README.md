# Refoss EM16 HTTP

Local polling integration for a legacy Refoss EM16 16-channel energy monitor. Home Assistant reads the device over its HTTP API. It does not use UDP discovery.

The built-in Refoss integration and the Refoss LAN custom integration (`refoss_lan`) both wait for a UDP reply on port 9988. This EM16 does not send that reply, so those integrations never see it. `POST http://<device-ip>/config` works.

Domain: `refoss_em16_http`.

[![Open your Home Assistant instance and show the Refoss EM16 HTTP repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=R4ZZB3RRY&repository=ha-refoss-em16&category=integration)
[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=refoss_em16_http)

## Install

Home Assistant 2026.1 or newer. The Marketplace (the built-in replacement for HACS, from 2026.11 onward) installs this repository from GitHub releases.

1. Open **Settings → Marketplace**.
2. Choose **Add from link** and enter `https://github.com/R4ZZB3RRY/ha-refoss-em16`. Connect GitHub if asked.
3. Open **Refoss EM16 HTTP** and install it. The first install of an integration with a config flow loads without a restart.
4. Open **Settings → Devices & services → Add Integration**, search for **Refoss EM16 HTTP**, and enter the device address.

On a Home Assistant version that still uses HACS as a custom integration: HACS → Integrations → Custom repositories → add this repository as an Integration, then download **Refoss EM16 HTTP** and restart if HACS asks you to.

## Setup

| Field | Required | Default |
| --- | --- | --- |
| Host | Yes | IP address or hostname, for example `172.18.50.55` |
| Name | No | `Refoss EM16` |
| Scan interval | No | 10 seconds (allowed range 5–3600) |

Setup calls `Appliance.System.All` and uses the device UUID as the config-entry unique id. Adding the same monitor again updates its address instead of creating a second copy.

The integration then polls `Appliance.Control.ElectricityX` (every channel, `channel` 65535) and `Appliance.System.Runtime`. Each request is signed `md5(messageId + key + timestamp)` with an empty key, sent as compact JSON (no spaces) with `Content-Length` and `Connection: close` on a new TCP connection, times out after 15 seconds, and is retried once. The shared Home Assistant HTTP session is not used: its keep-alive pool and default `json=` body (spaces, `Accept-Encoding`) are the requests this firmware drops. A failed electricity poll marks the sensors unavailable. It does not write zeros, which would look like the monthly energy counter reset.

To change the poll interval later, open the integration's options. To change the IP, use **Reconfigure** on the config entry.

## Device and entities

One device: manufacturer **Refoss**, model **EM16**, firmware and hardware version and MAC from `System.All`.

Channel numbers use the labels printed on the EM16 (the same map as the core Refoss integration): 1–6 are A1–A6, 7–12 are B1–B6, 13–18 are C1–C6. Entity names include the device name, so the default device name `Refoss EM16` produces:

| Entity ID | Measures |
| --- | --- |
| `sensor.refoss_em16_a1_power` | Power, W |
| `sensor.refoss_em16_a1_voltage` | Voltage, V |
| `sensor.refoss_em16_a1_current` | Current, A |
| `sensor.refoss_em16_a1_power_factor` | Power factor, 0–1 |
| `sensor.refoss_em16_a1_this_month_energy` | This month's energy, kWh |
| `sensor.refoss_em16_wi_fi_signal` | Wi-Fi signal, % (diagnostic) |

Replace `a1` with the channel label (`a2`, `b1`, `c6`, …). A custom device name changes the `refoss_em16` prefix. Unique IDs stay on the device UUID and do not change if you rename the device: `{uuid}_{channel}_power` (and `voltage`, `current`, `power_factor`, `this_month_energy`) and `{uuid}_wifi_signal`.

Channels whose voltage is under 1 V are still created. Unused inputs sit around 164 mV, so those entities are disabled by default. Enable them from the device page if you wire that input later. A channel with mains voltage and no load stays enabled, including one that has used energy this month.

### Energy dashboard

`this month energy` is `device_class: energy`, `state_class: total_increasing`, unit kWh. Add those entities under **Settings → Dashboards → Energy**.

The monitor stores watt-hours for the current month and resets the counter when the month changes. The integration reports that counter directly. `total_increasing` tells Home Assistant that a drop is a meter reset, so the dashboard keeps a continuous total across the rollover.

### Units

Checked against `homeassistant/components/refoss` and `Refoss/refoss-homeassistant` (`refoss_lan`), then against the live capture (`V × I × PF ≈ P`):

| Field | Raw unit in those projects | Reported here |
| --- | --- | --- |
| `power` | milliwatts, divided by 1000 to W | W |
| `voltage` | millivolts (they keep mV and suggest V) | V |
| `current` | milliamps (they keep mA and suggest A) | A |
| `factor` | power factor, 0–1 | power factor, 0–1 |
| `mConsume` | watt-hours for this month | kWh (`Wh / 1000`) |

A negative `mConsume` (energy returned) is reported as 0 kWh of consumption, which is what the core integration does for its consumption sensor.

The Wi-Fi value from `Appliance.System.Runtime` is a percentage (`signal: 99`), not dBm, so the diagnostic sensor is a percentage and not the signal-strength device class.
