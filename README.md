# Mi Fitness — Home Assistant

Unofficial Home Assistant integration that pulls health & fitness data (steps,
heart rate, sleep, vitality, SpO₂, weight, stand hours …) from the Xiaomi **Mi
Fitness / MiHealth** cloud. Data is read at the account level — whatever your
Xiaomi devices (bands, scales, …) sync to Mi Fitness shows up, regardless of
which device produced it.

> ⚠️ **Disclaimer — educational / unofficial.**
> Not affiliated with, authorized, or endorsed by Xiaomi. It talks to a private
> cloud API by reusing your own account session, which may break at any time and
> may be against Xiaomi's Terms of Service. Use at your own risk, with your own
> account only.

---

## Screenshot

![Mi Fitness health dashboard](mi_fitness_screenshot.png)

## Compatibility and credits

Based on [upstream MiFitnessHass](https://github.com/batareya16/MiFitnessHass) and contributions from [UxieVerity: CN endpoint fix](https://github.com/batareya16/MiFitnessHass/pull/1) and [SMS verification](https://github.com/batareya16/MiFitnessHass/pull/2). The integration combines those changes and parses the `&&&START&&&` prefix in SMS responses without changing verification checks. Mainland China accounts are supported; data availability varies by device. Original MIT license retained.

## Recent-window synchronization

Re-reads the last 48 hours at the configured interval (15 minutes by default) using the time-range API, inspired by [Xiaomi Health Connect Bridge](https://github.com/OhiyoX/xiaomi-health-connect-bridge) (MIT, Copyright 2026 OhiyoX). No historical cursor catch-up is needed. Daily totals are recomputed from deduplicated intervals; latest measurements carry their original timestamp and age. Sleep records can be corrected on subsequent polls, with corrected stage labels. Existing account setup is retained.

Live measurements before integration creation are excluded; daily totals cover the local calendar day. The 48-hour window limits card history and does not provide enough data to determine a multi-night sleep chronotype. Cloud upload delays remain possible; this is not a real-time medical monitor. Daily totals are derived from cloud records and may differ from app-side fusion.

## Original measurement charts

Heart rate and SpO₂ expose `samples_48h` as `[unix_seconds, value]` pairs. Use `type: custom:mi-fitness-measurement-card-v4` with `entity` set to your heart rate or blood oxygen sensor, and optional `hours: 48` (default 24). The chart displays actual measurement timestamps, not HA recorder timestamps. Historic measurements remain separate from live sensor state.

## Configurable synchronization and local history

Open Settings → Devices & Services → Mi Fitness → Configure. Choose 15, 30, 60 or 120 minutes for recent polling, and 0, 7, 30, 90 or 365 days for optional historical backfill. The default remains 15 minutes and backfill off. Recent 48-hour sensor data refreshes independently; one UTC calendar-day chunk of additional history is attempted after each successful poll, without replaying old data as current states. Completed metric/day chunks are tracked locally and failed chunks retried on future polls. Archive data is stored in a per-entry SQLite file in HA `.storage`; disabling backfill keeps existing records. Archive counts and progress are available on the heart rate and SpO₂ attributes. The chart still shows the recent 24/48-hour window; long-range archive visualization is not currently available. Data availability and completeness depend on the cloud. Historical imports can take days with long intervals, and the archive contains private health information: protect HA backups.

## Measurement and activity charts

The measurement card also supports steps, distance and calories as per-interval bars, and sleep as a stage timeline. Resting heart rate and weight can use the same measurement card when samples are available. These charts use actual measurement timestamps instead of Home Assistant update times.

### Important limitations

- The native Home Assistant Overview and entity-history graphs use Recorder state history, not the raw measurement series. They cannot display every historical measurement at its original timestamp through the normal entity API. Use the measurement card for the complete available 24/48-hour series. Reinstalling the integration or deleting Recorder history will not change this limitation.
- Historical backfill archives data locally; it does **not** backdate live sensor states or extend the current chart beyond 48 hours. There is no long-range archive viewer yet.
- Daily steps are derived from cloud intervals and may differ from the Mi Fitness app's fused daily total. Sleep scores are estimates; multi-night chronotype needs more history than the current snapshot provides. Missing samples remain missing.
- Cloud upload delays are independent of HA's polling interval. This is not a real-time medical monitoring system.

For release-specific changes, see [Releases](https://github.com/riyuexingchennnn/MiFitnessHass/releases).

## Features

- Sensors: steps, distance, calories, heart rate (avg/max/min/resting), sleep
  (duration, stages, estimated quality), vitality, stand hours, SpO₂, weight.
- Silent token refresh using `passToken` — survives `serviceToken` expiry
  without re-doing 2FA.
- Custom Lovelace cards for activity and sleep (in [`www/`](www/)).

---

## Installation (HACS)

1. HACS → **⋮** → **Custom repositories**.
2. Add `https://github.com/riyuexingchennnn/MiFitnessHass` as category **Integration**.
3. Install **Mi Fitness**, then restart Home Assistant.
4. **Settings → Devices & Services → Add Integration → Mi Fitness**.

### Manual install

Copy `custom_components/mi_fitness/` into your HA `config/custom_components/`
and restart.

---

## Setup

Two authentication paths in the config flow:

### A. Username + password (recommended)
Enter your Xiaomi account email/phone and password. If verification is required, follow the Xiaomi verification prompts in Home Assistant. For mainland China accounts select `cn`; SMS verification is supported. The integration stores a
`passToken` so it can refresh expired session tokens silently afterwards.

### B. Manual token entry
Advanced fallback for accounts where automated login fails. Supply credentials
obtained from your own Mi Fitness account session:

- `ssecurity`, `userId`, `cUserId` — from the `serviceLoginAuth2` response
- `passToken` — from the `serviceLoginAuth2` `Set-Cookie` header
- `serviceToken` — from the STS `Set-Cookie` header

Paste them into the form. `passToken` is optional but strongly recommended (it
enables silent refresh).

---

## Lovelace cards

The integration ships custom cards (in
[`custom_components/mi_fitness/www/`](custom_components/mi_fitness/www/)) and
**registers them automatically** — no manual resource setup needed.

For the original measurement series, add a manual card using your actual entity ID (the ID below is an example):

```yaml
type: custom:mi-fitness-measurement-card-v4
entity: sensor.mi_fitness_1234567890_heart_rate
title: Heart rate
hours: 24
```

Use `mode: interval` for steps/distance/calories or `mode: sleep` for the sleep duration entity. Hover or touch the chart to show a vertical dashed guide and the original measurement time and value (or sleep stage and duration). For the interactive card, use `type: custom:mi-fitness-measurement-card-v4`. If the card reports a configuration error, register `/mi_fitness/cards/mi-fitness-measurement-card.js` as a JavaScript module in Settings → Dashboards → Resources and refresh the frontend. Select 24 or 48 hours in the card. Click the chart to open a larger interactive window with the same samples. The plotting area is laid out at the available size while axis fonts, sample markers and line widths stay fixed. Sleep charts include a summary of stage durations and bedtime/wake-up time. Other included cards can be added individually:

```yaml
type: custom:mi-fitness-sleep-card

type: custom:mi-fitness-sleep-streak-card
goal_hours: 7
goal_minutes: 30
name: Sleep Goal

type: custom:mi-fitness-activity-card
step_goal: 6000

type: custom:mi-fitness-activity-streak-card
step_goal: 6000
name: Step Goal
```

The account is detected automatically from your entities — no `user_id` needed.
Only set it to disambiguate when you have **more than one** Mi Fitness account
configured:

```yaml
type: custom:mi-fitness-sleep-card
user_id: "1234567890"   # optional; the suffix in sensor.mi_fitness_<user_id>_…
```

> To find it manually: **Developer Tools → States**, filter `mi_fitness` — the
> number in the entity id (e.g. `sensor.mi_fitness_1234567890_steps_today`) is
> your `user_id`.

> After updating the integration, hard-refresh the browser (Ctrl+Shift+R) so
> the new card code loads.

---

## Privacy

No credentials or device identifiers are committed to this repository. Your account configuration is stored in your own Home Assistant instance. The local SQLite history archive contains private health information. Never commit HA configuration, health data, credentials or backups.

## License

[MIT](LICENSE)
