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

## China-region compatibility (1.0.9)

Based on [upstream MiFitnessHass](https://github.com/batareya16/MiFitnessHass) and contributions from [UxieVerity: CN endpoint fix](https://github.com/batareya16/MiFitnessHass/pull/1) and [SMS verification](https://github.com/batareya16/MiFitnessHass/pull/2). This release combines those changes and parses the `&&&START&&&` prefix in SMS responses without changing verification checks. Mainland China login was confirmed by a user on Home Assistant 2026.10.2; individual health metrics have not all been verified. Original MIT license retained.

## Recent-window synchronization (1.1.0)

Re-reads the last 48 hours every 15 minutes using the time-range API, inspired by [Xiaomi Health Connect Bridge](https://github.com/OhiyoX/xiaomi-health-connect-bridge) (MIT, Copyright 2026 OhiyoX). No historical cursor catch-up is needed. Daily totals are recomputed from deduplicated intervals; latest measurements carry their original timestamp and age. Sleep records can be corrected on subsequent polls, with corrected stage labels. Existing account setup is retained.

Live measurements before integration creation are excluded; daily totals cover the local calendar day. The 48-hour window limits card history and does not provide enough data to determine a multi-night sleep chronotype. Cloud upload delays remain possible; this is not a real-time medical monitor. Daily totals are derived from cloud records and may differ from app-side fusion.

## Features

- Sensors: steps, distance, calories, heart rate (avg/max/min/resting), sleep
  (duration, stages, quality, chronotype), vitality, stand hours, SpO₂, weight.
- Silent token refresh using `passToken` — survives `serviceToken` expiry
  without re-doing 2FA.
- Custom Lovelace cards for activity and sleep (in [`www/`](www/)).

---

## Installation (HACS)

1. HACS → **⋮** → **Custom repositories**.
2. Add `https://github.com/Fairy294/MiFitnessHass` as category **Integration**.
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

Just add them to a dashboard:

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

No credentials or device identifiers are committed to this repository. Your
tokens are stored only in your own Home Assistant instance
(`.storage/core.config_entries`) — never commit your HA config.

## License

[MIT](LICENSE)
