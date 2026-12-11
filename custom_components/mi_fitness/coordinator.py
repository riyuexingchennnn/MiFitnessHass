"""DataUpdateCoordinator for Mi Fitness."""

from __future__ import annotations

import json
import asyncio
from .archive import HistoryArchive
import logging
import time
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import MiFitnessApiError, MiFitnessAuthError, MiFitnessClient
from .auth import try_silent_token_refresh
from .const import (
    CONF_PASS_TOKEN, CONF_SYNC_INTERVAL, CONF_BACKFILL_DAYS, SYNC_INTERVAL_CHOICES, BACKFILL_DAY_CHOICES,
    CONF_SERVICE_TOKEN,
    CONF_SSECURITY,
    CONF_USER_ID,
    DOMAIN,
    KEY_CALORIES,
    KEY_HEART_RATE,
    KEY_RESTING_HEART_RATE,
    KEY_SLEEP,
    KEY_SPO2,
    KEY_STEPS,
    KEY_VITALITY,
    KEY_VALID_STAND,
    KEY_WEIGHT,
    SCAN_INTERVAL_MINUTES,
)

_LOGGER = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(minutes=SCAN_INTERVAL_MINUTES)
HISTORY_KEYS = (KEY_HEART_RATE, KEY_SLEEP, KEY_STEPS, KEY_CALORIES, KEY_SPO2, KEY_WEIGHT, KEY_RESTING_HEART_RATE, KEY_VITALITY, KEY_VALID_STAND)

# Sleep stage state codes from the API
_SLEEP_STATE_NAMES = {2: "deep", 3: "light", 4: "rem", 5: "awake"}


def _day_start_ts() -> int:
    """Unix timestamp of 00:00 local time today."""
    return int(dt_util.start_of_local_day().timestamp())


def _local_day_num() -> int:
    """Calendar day number in LOCAL time (so daily sensors reset at local
    midnight, not UTC midnight)."""
    return dt_util.now().toordinal()


def _parse_value(item: dict) -> Any:
    """Parse 'value' field from a data_list item (JSON string or raw)."""
    raw = item.get("value", "")
    if not raw:
        return {}
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        return raw


def _sleep_quality_score(
    duration: int,
    deep: int,
    rem: int,
    awake_count: int,
) -> int:
    """
    Calculate sleep quality score 0-100.

    Weights:
      30 % — duration proximity to 8h optimum
      35 % — deep sleep ratio (target ≥20 %)
      20 % — REM ratio (target ≥20 %)
      15 % — continuity (awake interruptions penalty)
    """
    if not duration or duration < 60:
        return 0

    # Duration score: best at 480 min (8h), -1 pt per 5 min away
    dur_score = max(0, 100 - abs(duration - 480) // 5)

    # Deep score: 20 % = 100 pts, linear
    deep_ratio = deep / duration if duration else 0
    deep_score = min(100, int(deep_ratio * 500))

    # REM score
    rem_ratio = rem / duration if duration else 0
    rem_score = min(100, int(rem_ratio * 500))

    # Continuity: lose 8 pts per awakening, min 40 pts
    continuity = max(40, 100 - (awake_count or 0) * 8)

    total = (
        dur_score  * 0.30
        + deep_score * 0.35
        + rem_score  * 0.20
        + continuity * 0.15
    )
    return round(total)


def _sleep_chronotype_6(history: list[dict]) -> str:
    """
    Classify into one of Xiaomi's 6 sleep animals using multi-night history.

    Based on actual Mi Fitness app descriptions:
      sheep      — early bed, sleeps VERY LITTLE (short duration, gets tired)
      penguin    — early bed, sleeps ok but EASILY AWAKENED (high awake count)
      brown_bear — healthy/normal schedule (22-23h), plenty of restful sleep
      koala      — stays up late, sleeps SOUNDLY once asleep (low awake, good deep)
      night_owl  — stays up late, sleeps RESTLESSLY (high awake count)
      shark      — very late and/or sleeps LITTLE (severely deprived)

    Uses averages over available history (ideally ≥7 nights).
    """
    records = [r for r in history if r.get("bedtime") and r.get("duration", 0) >= 120]
    if not records:
        return "brown_bear"

    bed_hours = []
    for r in records:
        bed_dt = dt_util.as_local(datetime.fromtimestamp(r["bedtime"], tz=dt_util.UTC))
        h = bed_dt.hour + bed_dt.minute / 60
        if h < 7:            # normalise midnight crossings: 00:30 → 24.5
            h += 24
        bed_hours.append(h)

    avg_bed      = sum(bed_hours) / len(bed_hours)
    avg_awake    = sum(r.get("awake_count", 0) for r in records) / len(records)
    avg_duration = sum(r.get("duration", 0) for r in records) / len(records)

    peaceful   = avg_awake < 1.5    # ≤1 awakening/night on average
    enough     = avg_duration >= 390  # ≥6.5h
    very_short = avg_duration < 300   # <5h — "sleeps very little"

    # Very late (after 01:30) or critically short sleep → Shark
    if avg_bed >= 25.5 or very_short:
        return "shark"

    # Late (23:00 – 01:30)
    if avg_bed >= 23.0:
        if not peaceful:
            return "night_owl"  # late + restless
        return "koala"          # late but sleeps soundly

    # Normal schedule (22:00 – 23:00)
    if avg_bed >= 22.0:
        if peaceful:
            return "brown_bear"
        return "night_owl"      # normal time but fragmented sleep

    # Early (<22:00)
    if not peaceful:
        return "penguin"        # early but easily awakened
    return "sheep"              # early + short/little sleep


def _stages_to_list(items: list[dict]) -> list[dict]:
    """
    Convert raw API sleep items into clean stage dicts.
    Each item: {start, end, state, label}
    """
    out = []
    for seg in items:
        state = seg.get("state", 0)
        out.append({
            "start": seg.get("start_time", 0),
            "end":   seg.get("end_time",   0),
            "state": state,
            "label": _SLEEP_STATE_NAMES.get(state, "unknown"),
        })
    return out


class MiFitnessCoordinator(DataUpdateCoordinator):
    """Polls Mi Fitness API and aggregates sensor data."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: MiFitnessClient,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self._client = client
        self._entry = entry
        self._entry_id = entry.entry_id
        self._sensor_data: dict[str, Any] = {}
        self._sleep_history: dict[str, dict] = {}
        self._steps_history: dict[str, dict] = {}
        self._step_buckets: dict[str, dict] = {}
        self._live_since = int(entry.created_at.timestamp())
        self._archive = HistoryArchive(hass.config.path(".storage", f"mi_fitness_history_{entry.entry_id}.sqlite"))
        self._archive_task = None
        self._request_lock = asyncio.Lock()
        self._backfill_days = 0
        self._history_status = {}
        self._archive_closing = False
        self.apply_options(entry.options)

    def apply_options(self, options):
        interval = options.get(CONF_SYNC_INTERVAL, SCAN_INTERVAL_MINUTES)
        days = options.get(CONF_BACKFILL_DAYS, 0)
        self.update_interval = timedelta(minutes=interval if interval in SYNC_INTERVAL_CHOICES else SCAN_INTERVAL_MINUTES)
        self._backfill_days = days if days in BACKFILL_DAY_CHOICES else 0

    async def async_close_archive(self):
        self._archive_closing = True
        if self._archive_task is not None:
            # Let an in-flight serial request finish before unloading the client.
            await self._archive_task

    async def _archive_recent(self, items, end):
        await self.hass.async_add_executor_job(self._archive.save, items, end - 48 * 3600, end)
        if not self._archive_closing and (self._archive_task is None or self._archive_task.done()):
            self._archive_task = self.hass.async_create_task(self._async_backfill_one_day())

    async def _async_backfill_one_day(self):
        try:
            # Include the partially covered boundary day of the rolling window.
            # The overlap is intentional and idempotent.
            last = int(time.time()) // 86400 - 2
            first = int(time.time()) // 86400 - self._backfill_days
            if self._backfill_days and not self._archive_closing:
                day, keys = await self.hass.async_add_executor_job(self._archive.pending, HISTORY_KEYS, first, last)
                if day is not None:
                    async with self._request_lock:
                        if self._backfill_days and not self._archive_closing:
                            start, end = day * 86400, (day + 1) * 86400
                            items, failed = await self.hass.async_add_executor_job(self._fetch_window, start, end, keys)
                            await self.hass.async_add_executor_job(self._archive.save, items, start, end, [k for k in keys if k not in failed], day)
            counts, covered = await self.hass.async_add_executor_job(self._archive.summary, first, last)
            self._history_status = {"counts":counts,"completed_metric_days":covered,"target_metric_days":max(0,last-first+1)*len(HISTORY_KEYS)}
        except Exception as exc:
            _LOGGER.warning("Mi Fitness archive backfill delayed: %s", type(exc).__name__)
            self._history_status["retry_pending"] = True


    def _fetch_window(self, start: int, end: int, keys=None) -> tuple[list[dict], list[str]]:
        items = []
        failures = []
        for key in (HISTORY_KEYS if keys is None else keys):
            try:
                items.extend(self._client.fetch_recent(key, start, end))
            except MiFitnessAuthError:
                raise
            except MiFitnessApiError:
                failures.append(key)
                _LOGGER.warning("Mi Fitness time-window fetch failed: %s", key)
            time.sleep(0.3)
        return items, failures

    async def _async_update_data(self) -> dict[str, Any]:
        """Re-read the most recent 48 hours and rebuild a coherent snapshot."""
        end = int(time.time())
        try:
            async with self._request_lock:
                items, failures = await self.hass.async_add_executor_job(
                    self._fetch_window, end - 48 * 3600, end,
                )
        except MiFitnessAuthError as exc:
            # ── Try silent serviceToken refresh using stored passToken ──────────
            # passToken-based auth skips 2FA (token was issued after completed 2FA).
            # If it works, we update credentials and retry on the next poll —
            # no user interaction required.
            pass_token = self._entry.data.get(CONF_PASS_TOKEN, "")
            user_id    = self._entry.data.get(CONF_USER_ID, "")
            if pass_token and user_id:
                _LOGGER.warning(
                    "serviceToken expired — attempting silent refresh with passToken"
                )
                creds = await self.hass.async_add_executor_job(
                    try_silent_token_refresh, pass_token, user_id
                )
                if creds.get("service_token"):
                    new_data = {**self._entry.data, CONF_SERVICE_TOKEN: creds["service_token"]}
                    if creds.get("ssecurity"):
                        new_data[CONF_SSECURITY] = creds["ssecurity"]
                        self._client.ssecurity = creds["ssecurity"]
                    # Do NOT update passToken — server rotates it on each exchange,
                    # and the new passToken gives different (wrong) ssecurity.
                    self._client.update_service_token(creds["service_token"])
                    self.hass.config_entries.async_update_entry(self._entry, data=new_data)
                    _LOGGER.warning("Silent refresh succeeded — resuming on next poll")
                    raise UpdateFailed(
                        "Credentials refreshed silently — data updates on next poll"
                    ) from exc
                _LOGGER.warning(
                    "Silent token refresh failed — passToken may have expired; "
                    "triggering user re-auth"
                )
            # Silent refresh unavailable or failed — ask the user
            self._entry.async_start_reauth(self.hass)
            raise UpdateFailed(f"Auth error (re-auth triggered): {exc}") from exc
        except MiFitnessApiError as exc:
            raise UpdateFailed(str(exc)) from exc

        if len(failures) == 9:
            raise UpdateFailed("All recent-window queries failed")
        # Reaggregate from scratch so corrected records replace previous totals.
        self._sensor_data = {}
        self._sleep_history = {}
        self._steps_history = {}
        self._step_buckets = {}
        unique = {}
        for item in items:
            ts = item.get("time")
            if not isinstance(ts, (int, float)) or not end - 48 * 3600 <= ts <= end:
                continue
            identity = (item.get("key"), ts)
            previous = unique.get(identity)
            if previous is None or (item.get("update_time") or 0) >= (previous.get("update_time") or 0):
                unique[identity] = item
        self._merge_items(sorted(unique.values(), key=lambda row: row["time"]))
        try:
            await self._archive_recent(items, end)
        except Exception as exc:
            _LOGGER.warning("Mi Fitness archive write delayed: %s", type(exc).__name__)
        self._sensor_data["archive_status"] = dict(self._history_status)
        self._sensor_data["sync_time"] = end
        self._sensor_data["failed_keys"] = failures
        _LOGGER.info("Mi Fitness recent sync: %d records, %d failed metrics", len(unique), len(failures))
        return dict(self._sensor_data)

    def _merge_items(self, items: list[dict]) -> None:
        """Merge new data_list items into aggregated sensor state."""
        now       = time.time()
        today     = _day_start_ts()
        tomorrow  = int((dt_util.start_of_local_day() + timedelta(days=1)).timestamp())

        # All records are bounded by the 48-hour query window.
        recent_cutoff = slow_cutoff = now - 48 * 3600

        touched_step_dates: set[str] = set()
        calories_today: list[dict] = []
        hr_readings: list[dict] = []
        extra_samples = {k: [] for k in ("steps_today", "distance_today", "calories_today", "resting_heart_rate", "weight", "vitality_high", "vitality_medium", "vitality_low")}
        heart_samples = []
        spo2_samples = []
        stand_hours_today_set: set[int] = set()

        for item in items:
            key = item.get("key", "")
            # Require actual measurement time, not upload time.
            measured = item.get("time")
            if not isinstance(measured, (int, float)) or not 0 < measured <= now:
                continue
            # Daily totals include the entire local day, not just the installation interval.
            daily = key in (KEY_STEPS, KEY_CALORIES, KEY_VALID_STAND, KEY_VITALITY)
            if not daily and key not in (KEY_SLEEP, KEY_HEART_RATE, KEY_SPO2) and measured < self._live_since:
                continue
            ts = measured
            val = _parse_value(item)

            # Interval samples are separate from daily totals; preserve the actual time.
            if isinstance(val, dict) and ts >= recent_cutoff:
                fields = {
                    KEY_STEPS: (("steps_today", "steps"), ("distance_today", "distance")),
                    KEY_CALORIES: (("calories_today", "calories"),),
                    KEY_WEIGHT: (("weight", "weight"),),
                    KEY_VITALITY: (("vitality_high", "daily_high_intensity_vitality"), ("vitality_medium", "daily_medium_intensity_vitality"), ("vitality_low", "daily_low_intensity_vitality")),
                }.get(key, ())
                for metric, field in fields:
                    value = val.get(field)
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < float("inf"):
                        extra_samples[metric].append([int(ts), value])
                if key == KEY_RESTING_HEART_RATE:
                    value = val.get("bpm") or val.get("heart_rate")
                    if isinstance(value, (int, float)) and 20 <= value <= 250:
                        extra_samples["resting_heart_rate"].append([int(ts), value])

            # ── Steps ─────────────────────────────────────────────────────
            if key == KEY_STEPS:
                if ts >= recent_cutoff and isinstance(val, dict):
                    date_str = dt_util.as_local(datetime.fromtimestamp(ts, tz=dt_util.UTC)).strftime("%Y-%m-%d")
                    hour     = dt_util.as_local(datetime.fromtimestamp(ts, tz=dt_util.UTC)).hour
                    # Dedupe by timestamp: the server re-sends the same interval
                    # with a new watermark as data accumulates. REPLACE (not add),
                    # otherwise a day inflates by the number of re-sends.
                    day = self._step_buckets.setdefault(date_str, {})
                    day[str(ts)] = {
                        "steps":    val.get("steps", 0),
                        "distance": val.get("distance", 0),
                        "calories": val.get("calories", 0),
                        "hour":     hour,
                    }
                    touched_step_dates.add(date_str)

            # ── Heart rate ────────────────────────────────────────────────
            elif key == KEY_HEART_RATE:
                if ts < recent_cutoff:
                    continue
                prev = self._sensor_data.get("heart_rate_ts", 0)
                if not isinstance(val, dict):
                    continue
                bpm = val.get("bpm") or val.get("heart_rate")
                if not isinstance(bpm, (int, float)) or not 20 <= bpm <= 250:
                    continue
                heart_samples.append([int(ts), bpm])
                if ts >= self._live_since and ts >= prev:
                    self._sensor_data["heart_rate"]      = bpm
                    self._sensor_data["heart_rate_ts"]   = ts
                    self._sensor_data["heart_rate_type"] = val.get("type", 0)
                if today <= ts < tomorrow:
                    hr_readings.append({"bpm": bpm})

            # ── Resting heart rate ────────────────────────────────────────
            elif key == KEY_RESTING_HEART_RATE:
                if ts < recent_cutoff:
                    continue
                prev = self._sensor_data.get("resting_hr_ts", 0)
                if ts >= prev and isinstance(val, dict) and (val.get("bpm") or val.get("heart_rate")):
                    self._sensor_data["resting_heart_rate"] = val.get("bpm") or val.get("heart_rate")
                    self._sensor_data["resting_hr_ts"]      = ts

            # ── Sleep ─────────────────────────────────────────────────────
            elif key == KEY_SLEEP:
                if ts >= recent_cutoff:
                    self._process_sleep(val, ts)

            # ── Calories ──────────────────────────────────────────────────
            elif key == KEY_CALORIES:
                if today <= ts < tomorrow:
                    calories_today.append(val)

            # ── Weight ────────────────────────────────────────────────────
            elif key == KEY_WEIGHT:
                if ts < slow_cutoff:
                    continue
                prev = self._sensor_data.get("weight_ts", 0)
                if ts > prev and isinstance(val, dict) and val.get("weight"):
                    self._sensor_data["weight"]    = val["weight"]
                    self._sensor_data["weight_ts"] = ts

            # ── SpO2 ──────────────────────────────────────────────────────
            elif key == KEY_SPO2:
                if ts < slow_cutoff:
                    continue
                if not isinstance(val, dict):
                    continue
                spo2_val = val.get("spo2") or val.get("value") or val.get("blood_oxygen")
                if not isinstance(spo2_val, (int, float)) or not 0 < spo2_val <= 100:
                    continue
                spo2_samples.append([int(ts), spo2_val])
                if ts >= self._live_since and ts >= self._sensor_data.get("spo2_ts", 0):
                    self._sensor_data["spo2"] = spo2_val
                    self._sensor_data["spo2_ts"] = ts

            # ── Vitality ──────────────────────────────────────────────────
            elif key == KEY_VITALITY:
                if ts < recent_cutoff:
                    continue
                prev_day = self._sensor_data.get("vitality_ts", 0)
                if ts >= today and ts >= prev_day and isinstance(val, dict):
                    self._sensor_data["vitality_high"]   = val.get("daily_high_intensity_vitality", 0)
                    self._sensor_data["vitality_medium"] = val.get("daily_medium_intensity_vitality", 0)
                    self._sensor_data["vitality_low"]    = val.get("daily_low_intensity_vitality", 0)
                    self._sensor_data["vitality_ts"]     = ts

            # ── Valid stand ───────────────────────────────────────────────
            elif key == KEY_VALID_STAND:
                if today <= ts < tomorrow:
                    stand_hours_today_set.add(dt_util.as_local(datetime.fromtimestamp(ts, tz=dt_util.UTC)).hour)

        # History is separate from the live state: retain original measurement timestamps.
        self._sensor_data["heart_rate_samples"] = sorted(heart_samples)
        self._sensor_data["spo2_samples"] = sorted(spo2_samples)
        for metric, samples in extra_samples.items():
            self._sensor_data[f"{metric}_samples"] = sorted(samples)

        # Steps: rebuild day totals from deduped buckets (sum of unique-ts values)
        if touched_step_dates:
            # prune buckets older than 14 days
            cutoff_str = (dt_util.now() - timedelta(days=14)).strftime("%Y-%m-%d")
            self._step_buckets = {
                d: b for d, b in self._step_buckets.items() if d >= cutoff_str
            }
            # derive per-day totals from the deduped buckets
            self._steps_history = {}
            for date_str, buckets in self._step_buckets.items():
                self._steps_history[date_str] = {
                    "date":     date_str,
                    "steps":    sum(b["steps"]    for b in buckets.values()),
                    "distance": sum(b["distance"] for b in buckets.values()),
                    "calories": sum(b["calories"] for b in buckets.values()),
                }
            today_str = dt_util.as_local(datetime.fromtimestamp(today, tz=dt_util.UTC)).strftime("%Y-%m-%d")
            tb = self._step_buckets.get(today_str)
            if tb:
                self._sensor_data["steps_today"]         = sum(b["steps"]    for b in tb.values())
                self._sensor_data["distance_today"]      = sum(b["distance"] for b in tb.values())
                self._sensor_data["step_calories_today"] = sum(b["calories"] for b in tb.values())
                hourly: dict[int, dict] = {}
                for b in tb.values():
                    he = hourly.setdefault(b["hour"], {"steps": 0, "distance": 0})
                    he["steps"]    += b["steps"]
                    he["distance"] += b["distance"]
                self._sensor_data["steps_hourly"] = [
                    {"hour": h, "steps": v["steps"], "distance": v["distance"]}
                    for h, v in sorted(hourly.items())
                ]
            self._sensor_data["steps_history_14d"] = sorted(
                self._steps_history.values(), key=lambda x: x["date"], reverse=True
            )[:14]

        if calories_today:
            self._sensor_data["calories_today"] = sum(
                v.get("calories", 0) for v in calories_today if isinstance(v, dict)
            )

        if hr_readings:
            bpms = [v["bpm"] for v in hr_readings if isinstance(v, dict) and v.get("bpm")]
            if bpms:
                self._sensor_data["heart_rate_avg_today"] = round(sum(bpms) / len(bpms))
                self._sensor_data["heart_rate_max_today"] = max(bpms)
                self._sensor_data["heart_rate_min_today"] = min(bpms)

        if stand_hours_today_set:
            prev_set = set(self._sensor_data.get("stand_hours_list", []))
            merged   = sorted(prev_set | stand_hours_today_set)
            self._sensor_data["stand_hours_list"]  = merged
            self._sensor_data["stand_hours_today"] = len(merged)

        # Rebuild history + compute chronotype from full history (not single night)
        history_list = self._build_sleep_history_list()
        self._sensor_data["sleep_history_14d"] = history_list
        if len(history_list) >= 7:
            self._sensor_data["sleep_chronotype"] = _sleep_chronotype_6(history_list)

    # ── Sleep processing ──────────────────────────────────────────────────────

    def _process_sleep(self, val: Any, ts: int) -> None:
        """Extract all sleep fields, compute quality/efficiency, update history."""
        if not isinstance(val, dict):
            return
        bedtime = val.get("bedtime", 0)
        if not bedtime:
            return

        # Only update current sleep record if this is newer
        prev_bedtime = self._sensor_data.get("sleep_bedtime", 0)
        if bedtime < prev_bedtime:
            return

        wakeup      = val.get("device_wake_up_time") or val.get("wake_up_time") or 0
        duration    = val.get("sleep_duration") or val.get("duration") or 0
        if not wakeup and duration:
            wakeup = bedtime + duration * 60
        if wakeup <= bedtime or wakeup > time.time() or wakeup < self._live_since:
            return
        deep        = val.get("sleep_deep_duration", 0)
        light       = val.get("sleep_light_duration", 0)
        rem         = val.get("sleep_rem_duration", val.get("rem_duration", 0))
        avg_hr      = val.get("avg_hr", 0)
        max_hr      = val.get("max_hr", 0)
        min_hr      = val.get("min_hr", 0)
        awake_count = val.get("awake_count", 0)
        stages_raw  = val.get("items", [])

        stages = _stages_to_list(stages_raw) if stages_raw else []
        stages = sorted(({**seg, "start": max(bedtime, seg["start"]), "end": min(wakeup, seg["end"])} for seg in stages if min(wakeup, seg["end"]) > max(bedtime, seg["start"])), key=lambda seg: seg["start"])
        # Use non-overlapping actual stage intervals when complete, not an
        # inconsistent cloud summary duration (which may include other sessions).
        if stages and stages[0]["start"] == bedtime and stages[-1]["end"] == wakeup and all(a["end"] == b["start"] for a,b in zip(stages, stages[1:])) and all(seg["label"] != "unknown" for seg in stages):
            totals = {label: sum(seg["end"] - seg["start"] for seg in stages if seg["label"] == label) for label in ("deep", "light", "rem")}
            deep, light, rem = (round(totals[k] / 60) for k in ("deep", "light", "rem"))
            duration = deep + light + rem
        elif not 0 < duration <= (wakeup - bedtime) / 60:
            # A summary larger than the entire session cannot be accurate.
            duration = deep + light + rem
            if not 0 < duration <= (wakeup - bedtime) / 60:
                return
        quality = _sleep_quality_score(duration, deep, rem, awake_count)
        time_in_bed = (wakeup - bedtime) / 60 if wakeup > bedtime else duration
        efficiency  = min(100, round(duration / time_in_bed * 100)) if time_in_bed > 0 else 0

        self._sensor_data.update({
            "sleep_bedtime":     bedtime,
            "sleep_wakeup":      wakeup,
            "sleep_duration":    duration,
            "sleep_deep":        deep,
            "sleep_light":       light,
            "sleep_rem":         rem,
            "sleep_avg_hr":      avg_hr,
            "sleep_max_hr":      max_hr,
            "sleep_min_hr":      min_hr,
            "sleep_awake_count": awake_count,
            "sleep_ts":          ts,
            "sleep_quality":     quality,
            "sleep_efficiency":  efficiency,
            "sleep_stages":      stages,
        })

        # Update 14-day history dict (keyed by local date of bedtime)
        date_str = dt_util.as_local(datetime.fromtimestamp(bedtime, tz=dt_util.UTC)).strftime("%Y-%m-%d")
        self._sleep_history[date_str] = {
            "date":        date_str,
            "bedtime":     bedtime,
            "wakeup":      wakeup,
            "duration":    duration,
            "deep":        deep,
            "light":       light,
            "rem":         rem,
            "awake_count": awake_count,
            "quality":     quality,
            "efficiency":  efficiency,
        }

        # Prune to 14 days
        cutoff = dt_util.now().strftime("%Y-%m-%d")
        cutoff_dt = dt_util.now() - timedelta(days=14)
        cutoff_str = cutoff_dt.strftime("%Y-%m-%d")
        self._sleep_history = {
            k: v for k, v in self._sleep_history.items() if k >= cutoff_str
        }

    def _build_sleep_history_list(self) -> list[dict]:
        """Return sleep history sorted newest-first (max 14 entries)."""
        return sorted(
            self._sleep_history.values(),
            key=lambda x: x["date"],
            reverse=True,
        )[:14]
