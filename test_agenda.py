"""Offline checks for agenda.py (no network, no real calendar CLIs)."""

import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import agenda

LOCAL = timezone(timedelta(hours=-5), "EST")
NOW = datetime(2026, 12, 26, 9, 0, tzinfo=LOCAL)


def make_event(start, **extra):
    event = {"summary": "Private event title", "start": start, "end": start}
    event.update(extra)
    return event


def ok(payload):
    return subprocess.CompletedProcess(
        args=["cli"], returncode=0, stdout=json.dumps(payload), stderr=""
    )


def failed(returncode=1, stderr="Error: profiles not found"):
    return subprocess.CompletedProcess(
        args=["cli"], returncode=returncode, stdout="", stderr=stderr
    )


class AgendaTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cache = Path(self._tmp.name) / "agenda_cache.json"

    def google_only(self, result):
        finder = mock.patch.object(
            agenda, "_find_binary",
            side_effect=lambda p: "google-cli" if p.key == "google" else None,
        )
        runner = mock.patch.object(agenda, "_run_cli", return_value=result)
        finder.start()
        started = runner.start()
        self.addCleanup(finder.stop)
        self.addCleanup(runner.stop)
        return started

    def test_returns_earliest_upcoming_timed_event_today(self):
        payload = {
            "coverage": {"complete": True},
            "events": [
                make_event({"date": "2026-12-26"}),                       # all-day
                make_event({"dateTime": "2026-12-26T08:00:00-05:00"}),    # past
                make_event({"dateTime": "2026-12-26T15:00:00-05:00"}),
                make_event({"dateTime": "2026-12-26T11:30:00-05:00"}),
                make_event({"dateTime": "2026-12-26T10:00:00-05:00"}, status="cancelled"),
                make_event({"dateTime": "2026-12-27T09:00:00-05:00"}),    # tomorrow
            ],
        }
        runner = self.google_only(ok(payload))
        result = agenda.next_event(now=NOW, cache_path=self.cache)
        self.assertEqual(result, datetime(2026, 12, 26, 11, 30, tzinfo=LOCAL))
        self.assertIsNotNone(result.tzinfo)
        argv = runner.call_args[0][0]
        self.assertEqual(argv[:2], ["google-cli", "agenda"])
        self.assertIn("--data-source", argv)
        self.assertIn("live", argv)
        self.assertIn("2026-12-26T00:00:00-05:00", argv)
        self.assertIn("2026-12-27T00:00:00-05:00", argv)

    def test_returns_none_when_no_remaining_events_today(self):
        payload = {"events": [
            make_event("2026-12-26T08:00:00-05:00"),
            make_event("2026-12-26"),
            make_event("2026-12-27T09:00:00-05:00"),
        ]}
        self.google_only(ok(payload))
        self.assertIsNone(agenda.next_event(now=NOW, cache_path=self.cache))

    def test_event_starting_now_counts_as_next(self):
        self.google_only(ok({"events": [make_event("2026-12-26T09:00:00-05:00")]}))
        self.assertEqual(
            agenda.next_event(now=NOW, cache_path=self.cache), NOW
        )

    def test_all_day_flags_string_dates_and_graph_shape(self):
        payload = {"data": {"items": [
            make_event("2026-12-26"),                                   # bare date
            make_event({"dateTime": "2026-12-26T09:30:00", "timeZone": "EST"}, isAllDay=True),
            make_event({"dateTime": "2026-12-26T14:00:00.0000000", "timeZone": "Eastern Standard Time"},
                       isAllDay=False),
            {"subject": "All day flag", "isAllDay": True, "start": "2026-12-26T10:00:00-05:00"},
        ]}}
        self.google_only(ok(payload))
        self.assertEqual(
            agenda.next_event(now=NOW, cache_path=self.cache),
            datetime(2026, 12, 26, 14, 0, tzinfo=LOCAL),
        )

    def test_utc_now_and_utc_event(self):
        now_utc = datetime(2026, 12, 26, 14, 0, tzinfo=timezone.utc)
        payload = {"events": [make_event("2026-12-26T15:30:00Z")]}
        self.google_only(ok(payload))
        result = agenda.next_event(now=now_utc, cache_path=self.cache)
        self.assertEqual(result, datetime(2026, 12, 26, 15, 30, tzinfo=timezone.utc))
        self.assertIsNotNone(result.tzinfo)

    def test_failure_without_cache_raises_without_leaking_stderr(self):
        self.google_only(failed(stderr="Error: token SECRET-VALUE rejected"))
        with self.assertRaises(agenda.AgendaUnavailable) as ctx:
            agenda.next_event(now=NOW, cache_path=self.cache)
        message = str(ctx.exception)
        self.assertIn("google", message)
        self.assertIn("exit 1", message)
        self.assertNotIn("SECRET-VALUE", message)

    def test_no_cli_and_no_cache_raises(self):
        with mock.patch.object(agenda, "_find_binary", return_value=None):
            with self.assertRaises(agenda.AgendaUnavailable) as ctx:
                agenda.next_event(now=NOW, cache_path=self.cache)
        self.assertIn("no calendar CLI", str(ctx.exception))

    def test_failure_falls_back_to_fresh_cache(self):
        target = datetime(2026, 12, 26, 15, 0, tzinfo=LOCAL)
        agenda.write_cache(target, now=NOW, source="google", cache_path=self.cache)
        self.google_only(failed())
        self.assertEqual(agenda.next_event(now=NOW + timedelta(hours=1), cache_path=self.cache), target)

    def test_fresh_cache_with_no_events_returns_none(self):
        agenda.write_cache(None, now=NOW, source="google", cache_path=self.cache)
        self.google_only(failed())
        self.assertIsNone(agenda.next_event(now=NOW + timedelta(hours=1), cache_path=self.cache))

    def test_stale_cache_raises(self):
        agenda.write_cache(
            datetime(2026, 12, 26, 20, 0, tzinfo=LOCAL), now=NOW, source="google", cache_path=self.cache
        )
        self.google_only(failed())
        with self.assertRaises(agenda.AgendaUnavailable) as ctx:
            agenda.next_event(now=NOW + timedelta(hours=7), cache_path=self.cache)
        self.assertIn("stale", str(ctx.exception))

    def test_cache_from_previous_day_raises(self):
        yesterday = NOW - timedelta(days=1)
        agenda.write_cache(
            datetime(2026, 12, 25, 20, 0, tzinfo=LOCAL), now=yesterday,
            source="google", cache_path=self.cache,
        )
        self.google_only(failed())
        with self.assertRaises(agenda.AgendaUnavailable) as ctx:
            agenda.next_event(now=NOW, cache_path=self.cache)
        self.assertIn("not for today", str(ctx.exception))

    def test_cache_event_already_passed_raises(self):
        agenda.write_cache(
            datetime(2026, 12, 26, 9, 30, tzinfo=LOCAL), now=NOW, source="google", cache_path=self.cache
        )
        self.google_only(failed())
        with self.assertRaises(agenda.AgendaUnavailable) as ctx:
            agenda.next_event(now=NOW + timedelta(hours=1), cache_path=self.cache)
        self.assertIn("passed", str(ctx.exception))

    def test_cache_from_future_raises(self):
        agenda.write_cache(
            datetime(2026, 12, 26, 15, 0, tzinfo=LOCAL), now=NOW, source="google", cache_path=self.cache
        )
        self.google_only(failed())
        with self.assertRaises(agenda.AgendaUnavailable) as ctx:
            agenda.next_event(now=NOW - timedelta(hours=1), cache_path=self.cache)
        self.assertIn("future", str(ctx.exception).lower())

    def test_corrupt_cache_raises(self):
        self.cache.write_text("{not json", encoding="utf-8")
        self.google_only(failed())
        with self.assertRaises(agenda.AgendaUnavailable) as ctx:
            agenda.next_event(now=NOW, cache_path=self.cache)
        self.assertIn("not valid JSON", str(ctx.exception))

    def test_read_cache_exposes_date_freshness_and_source(self):
        target = datetime(2026, 12, 26, 15, 0, tzinfo=LOCAL)
        agenda.write_cache(target, now=NOW, source="google", cache_path=self.cache)
        cached = agenda.read_cache(NOW + timedelta(hours=2), cache_path=self.cache)
        self.assertEqual(cached.next_event, target)
        self.assertEqual(cached.date.isoformat(), "2026-12-26")
        self.assertEqual(cached.fetched_at, NOW)
        self.assertEqual(cached.source, "google")
        self.assertEqual(cached.age(NOW + timedelta(hours=2)), timedelta(hours=2))

    def test_write_cache_stores_only_four_privacy_safe_fields(self):
        target = datetime(2026, 12, 26, 15, 0, tzinfo=LOCAL)
        agenda.write_cache(target, now=NOW, source="google", cache_path=self.cache)
        doc = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(set(doc), {"date", "next_event", "fetched_at", "source"})
        text = self.cache.read_text(encoding="utf-8")
        self.assertNotIn("Private event title", text)
        self.assertNotIn("summary", text)

    def test_write_cache_validates_input(self):
        with self.assertRaises(ValueError):
            agenda.write_cache(
                datetime(2026, 12, 27, 15, 0, tzinfo=LOCAL), now=NOW,
                source="google", cache_path=self.cache,
            )
        with self.assertRaises(ValueError):
            agenda.write_cache(
                datetime(2026, 12, 26, 15, 0, tzinfo=LOCAL), now=NOW,
                source="google token=abc", cache_path=self.cache,
            )
        with self.assertRaises(ValueError):
            agenda.write_cache(
                datetime(2026, 12, 26, 8, 0, tzinfo=LOCAL), now=NOW,
                source="google", cache_path=self.cache,
            )
        self.assertFalse(self.cache.exists())

    def test_partial_source_failure_never_silently_narrows(self):
        def fake_run(argv):
            if argv[0] == "google-cli":
                return failed()
            return ok({"value": [make_event({"dateTime": "2026-12-26T10:00:00"}, isAllDay=False)]})

        def fake_find(provider):
            return provider.key + "-cli"

        with mock.patch.object(agenda, "_find_binary", side_effect=fake_find), \
                mock.patch.object(agenda, "_run_cli", side_effect=fake_run):
            with self.assertRaises(agenda.AgendaUnavailable) as ctx:
                agenda.next_event(now=NOW, cache_path=self.cache)
        self.assertIn("google", str(ctx.exception))

        cached_time = datetime(2026, 12, 26, 16, 0, tzinfo=LOCAL)
        agenda.write_cache(cached_time, now=NOW, source="google", cache_path=self.cache)
        with mock.patch.object(agenda, "_find_binary", side_effect=fake_find), \
                mock.patch.object(agenda, "_run_cli", side_effect=fake_run):
            self.assertEqual(
                agenda.next_event(now=NOW + timedelta(minutes=30), cache_path=self.cache),
                cached_time,
            )

    def test_outlook_only_source_is_wired_read_only(self):
        payload = {"value": [
            {"subject": "Standup", "isAllDay": False, "status": "confirmed",
             "start": {"dateTime": "2026-12-26T10:00:00", "timeZone": "Eastern Standard Time"}},
        ]}
        finder = mock.patch.object(
            agenda, "_find_binary",
            side_effect=lambda p: "outlook-cli" if p.key == "outlook" else None,
        )
        runner = mock.patch.object(agenda, "_run_cli", return_value=ok(payload))
        with finder, runner as run:
            result = agenda.next_event(now=NOW, cache_path=self.cache)
        self.assertEqual(result, datetime(2026, 12, 26, 10, 0, tzinfo=LOCAL))
        argv = run.call_args[0][0]
        self.assertEqual(argv[:3], ["outlook-cli", "events", "range"])
        self.assertIn("live", argv)

    def test_refresh_cache_snapshot_round_trip(self):
        target = datetime(2026, 12, 26, 15, 0, tzinfo=LOCAL)
        self.google_only(ok({"events": [make_event("2026-12-26T15:00:00-05:00")]}))
        result = agenda.refresh_cache(NOW, source="google", cache_path=self.cache)
        self.assertEqual(result, target)
        cached = agenda.read_cache(NOW + timedelta(minutes=5), cache_path=self.cache)
        self.assertEqual(cached.next_event, target)
        self.assertEqual(cached.source, "google")

    def test_refresh_cache_refuses_to_write_when_live_unavailable(self):
        self.google_only(failed())
        with self.assertRaises(agenda.AgendaUnavailable):
            agenda.refresh_cache(NOW, source="google", cache_path=self.cache)
        self.assertFalse(self.cache.exists())

    def test_naive_now_gets_local_timezone(self):
        self.google_only(ok({"events": [make_event("2026-12-26T15:00:00-05:00")]}))
        naive_now = datetime(2026, 12, 26, 9, 0)
        result = agenda.next_event(now=naive_now, cache_path=self.cache)
        self.assertIsNotNone(result.tzinfo)
        self.assertEqual(result.hour, 15)

    def test_parse_event_starts_accepts_bare_list_and_epoch(self):
        starts = agenda.parse_event_starts([
            make_event(1798300000),  # epoch seconds
            make_event({"dateTime": "2026-12-26T15:00:00-05:00"}),
        ], timezone.utc)
        self.assertEqual(len(starts), 2)
        self.assertTrue(all(s.tzinfo is not None for s in starts))


if __name__ == "__main__":
    unittest.main()
