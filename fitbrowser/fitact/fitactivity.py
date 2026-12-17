"""FitActivity: loads a single .FIT file - from a path or an already-open
stream - and exposes it as one activity (or, for a multisport activity, as
one activity per leg).
"""

import os
import sys
from datetime import timedelta, timezone

from garmin_fit_sdk import Decoder, Stream

from .activities import Activities, Activity, KNOWN_SPORTS


SEMICIRCLE_TO_DEGREE = 180 / 2147483648
INVALID_LAT_LON = 0x7FFFFFFF
FIT_EPOCH = 631065600  # seconds between the Unix epoch and the FIT epoch (1989-12-31T00:00:00Z)


class FitActivity(Activities):
    """Loads a single .FIT file - from a path or an already-open binary
    stream - and exposes the activity (or activities) in it. Public API
    mirrors TcxActivities/AppleHealthActivity: list_activities,
    summarize_activity, extract_records, extract_pauses, extract_elevation
    (plus __iter__/__len__/__contains__/__getitem__, from the shared
    Activities base class). The timestamp argument to summarize_activity/
    extract_records/extract_pauses/extract_elevation must match one that
    list_activities returns, the same as the other classes, for full API
    compatibility when a ZippedActivities or MergedActivities delegates
    here.

    A FIT file normally holds a single activity. A multisport activity
    (triathlon, duathlon, ...) is one file with one session message per leg
    - including the transitions between them - and a single stream of
    record/event messages through all of them. Each leg other than a
    transition becomes an activity of its own, with the records and events
    that fall within its session's time span, so a triathlon shows up as
    separate swimming, cycling and running activities.
    """

    # Session sports that are not activities of their own: the transitions
    # between the legs of a multisport activity.
    SKIPPED_SPORTS = {'transition'}

    def __init__(self, source, name=None, callback=None):
        """source: a path (str/os.PathLike) to a .FIT file, or an
        already-open binary stream - a file object, a zipfile.ZipExtFile,
        or anything else Stream.from_buffered_reader accepts.
        name: identifier for this file (summarize_activity's 'id', and
        used in error messages); defaults to the path, or to the stream's
        own `name` attribute if it has one.
        callback: if not None, called with each Activity once the file has
        been loaded (legs without a determinable start time are skipped).
        """
        if isinstance(source, (str, os.PathLike)):
            self.name = name if name is not None else str(source)
            self.messages = self._decode_fit(Stream.from_file(source))
        else:
            self.name = name if name is not None else getattr(source, 'name', None)
            self.messages = self._decode_fit(Stream.from_buffered_reader(source))

        self.utc_offset_seconds = self._extract_utc_offset_seconds(self.messages)
        self._legs = {}  # local start time (datetime) -> leg dict, see _split_legs
        for leg in self._split_legs(self.messages):
            start_time, start_lat, start_lng = self._session_start(leg['session'], leg['records'])
            start_time = self._to_local_datetime(start_time, self.utc_offset_seconds)
            if start_time is None:
                continue
            if start_time in self._legs:
                print(f'warning: {self.name}: a session starts at the same time as another one, excluding it',
                      file=sys.stderr)
                continue
            leg['start_time'] = start_time
            leg['start_lat'] = self._semicircles_to_degrees(start_lat)
            leg['start_lng'] = self._semicircles_to_degrees(start_lng)
            self._legs[start_time] = leg

        super().__init__(sorted(self._legs.keys()))
        if callback is not None:
            for timestamp in self.list_activities():
                callback(Activity(self, timestamp))

    def summarize_activity(self, timestamp):
        """Summary dict for the activity starting at timestamp: id,
        timestamp, sport, distance_m, duration_s, start_lat, start_lng,
        ascent, descent (meters, as returned by extract_elevation).
        """
        leg = self._leg(timestamp)
        records = self.extract_records(timestamp)
        total_distance_m, total_duration_s = self._totals(leg, records, self.extract_pauses(timestamp))
        if total_distance_m is None and total_duration_s is None and records:
            # incomplete track (or no session totals): the track's own totals
            total_distance_m, total_duration_s = records[-1]['distance_m'], records[-1]['duration_s']
        elevation = self._elevation(leg, records)

        return {
            'id': self.name,
            'timestamp': leg['start_time'],
            'sport': self._sport(leg['session']),
            'distance_m': total_distance_m,
            'duration_s': total_duration_s,
            'start_lat': leg['start_lat'],
            'start_lng': leg['start_lng'],
            'ascent': elevation['ascent'],
            'descent': elevation['descent'],
        }

    def extract_records(self, timestamp):
        """GPS records for the activity starting at timestamp: a list of
        {lat, lng, time (ISO 8601 string), ele, heart_rate, distance_m,
        duration_s} - the last two cumulative from the start (see
        Activities.add_cumulative_fields), from the device's own record
        distances, ending at the session's total_distance/total_timer_time
        - unless those cover more than the track does
        (Activities.stored_totals), in which case they aren't used.
        """
        leg = self._leg(timestamp)
        records = self._extract_records_from_messages(leg['records'], self.utc_offset_seconds)
        self.add_heart_rate(records, self._extract_heart_rate_from_messages(leg['records']))
        pauses = self.extract_pauses(timestamp)
        return self.add_cumulative_fields(records, pauses, *self._totals(leg, records, pauses))

    def _totals(self, leg, records, pauses):
        # (total_distance_m, total_duration_s) from the session summary -
        # (None, None) if they cover more than the track (see stored_totals).
        session = leg['session']
        return self.stored_totals(leg['start_time'], records, pauses,
                                  session.get('total_distance'), session.get('total_timer_time'))

    def extract_pauses(self, timestamp):
        """Pause intervals for the activity starting at timestamp: a list of
        {start, end} (ISO 8601 strings), derived from the FIT file's timer
        stop/start events.
        """
        return self._extract_pauses_from_messages(self._leg(timestamp)['events'], self.utc_offset_seconds)

    def extract_elevation(self, timestamp):
        """{ascent, descent} in meters for the activity starting at
        timestamp, from the device's own session summary when present,
        otherwise estimated from its GPS records.
        """
        return self._elevation(self._leg(timestamp), self.extract_records(timestamp))

    def _leg(self, timestamp):
        leg = self._legs.get(timestamp)
        if leg is None:
            available = ', '.join(t.isoformat() for t in self.list_activities()) or '(none)'
            raise ValueError(f'No activity in {self.name} starts at {timestamp.isoformat()}. Available: {available}')
        return leg

    # --- FIT message decoding/parsing (private) -------------------------

    @classmethod
    def _decode_fit(cls, stream):
        """Decode a garmin_fit_sdk.Stream into its dict of FIT messages."""
        decoder = Decoder(stream)
        messages, errors = decoder.read()
        if errors:
            raise RuntimeError(f'FIT decode errors: {errors}')
        return messages

    @classmethod
    def _split_legs(cls, messages):
        # The file's activities, as a list of {'session': session message
        # (a dict, {} if there is none), 'records': [record messages],
        # 'events': [event messages]}. A file with at most one session
        # (other than transitions) is a single activity with all of the
        # file's records and events. With more, each session is one leg of
        # a multisport activity, and gets the records and events between
        # its start and end; transitions are left out.
        records = messages.get('record_mesgs', [])
        events = messages.get('event_mesgs', [])
        all_sessions = messages.get('session_mesgs', [])
        sessions = [s for s in all_sessions if s.get('sport') not in cls.SKIPPED_SPORTS]
        if len(sessions) <= 1:
            return [{'session': sessions[0] if sessions else {}, 'records': records, 'events': events}]

        starts = sorted(s['start_time'] for s in all_sessions if s.get('start_time') is not None)
        legs = []
        for session in sessions:
            start = session.get('start_time')
            if start is None:
                continue
            next_start = next((t for t in starts if t > start), None)
            end = cls._session_end(session, next_start)

            # A message at the very start of the next session belongs to that one.
            def within(mesg, start=start, end=end, next_start=next_start):
                time = mesg.get('timestamp')
                return (time is not None and start <= time
                        and (end is None or time <= end) and (next_start is None or time < next_start))

            legs.append({
                'session': session,
                'records': [mesg for mesg in records if within(mesg)],
                'events': [mesg for mesg in events if within(mesg)],
            })
        return legs

    @classmethod
    def _session_end(cls, session, next_start):
        # When a session (with a start_time) ended, as a UTC datetime: its
        # start plus its total elapsed time, else its own timestamp (a
        # session message is written as it ends), else the start of the
        # next session - None if none of these is known.
        elapsed = session.get('total_elapsed_time')
        if elapsed is not None:
            return session['start_time'] + timedelta(seconds=elapsed)
        if session.get('timestamp') is not None and session['timestamp'] > session['start_time']:
            return session['timestamp']
        return next_start

    @classmethod
    def _extract_utc_offset_seconds(cls, messages):
        # The FIT SDK decodes "timestamp" fields as proper UTC datetimes,
        # but a device's local wall-clock time isn't stored anywhere as a
        # timezone - it has to be derived. The "activity" message's
        # local_timestamp field is the FIT-documented way to do this: it's
        # the same instant as timestamp, but expressed as if it were UTC,
        # so the delta between the two is the device's configured UTC
        # offset in seconds.
        for mesg in messages.get('activity_mesgs', []):
            timestamp = mesg.get('timestamp')
            local_timestamp = mesg.get('local_timestamp')
            if timestamp is not None and local_timestamp is not None:
                timestamp_fit_epoch_seconds = timestamp.timestamp() - FIT_EPOCH
                return round(local_timestamp - timestamp_fit_epoch_seconds)

        # Fallback: device_settings' own record of its configured UTC offset.
        for mesg in messages.get('device_settings_mesgs', []):
            offset = mesg.get('time_offset')
            if offset:
                return int(offset)

        return 0

    @classmethod
    def _to_local_datetime(cls, timestamp, utc_offset_seconds):
        if timestamp is None:
            return None
        local_tz = timezone(timedelta(seconds=utc_offset_seconds))
        return timestamp.astimezone(local_tz)

    @classmethod
    def _to_local_iso(cls, timestamp, utc_offset_seconds):
        local_dt = cls._to_local_datetime(timestamp, utc_offset_seconds)
        return local_dt.isoformat() if local_dt is not None else None

    @classmethod
    def _sport(cls, session):
        sport = session.get('sport')
        return sport if sport in KNOWN_SPORTS else 'moving'

    @classmethod
    def _semicircles_to_degrees(cls, value):
        if value is None or value == INVALID_LAT_LON:
            return None
        return value * SEMICIRCLE_TO_DEGREE

    @classmethod
    def _extract_records_from_messages(cls, record_mesgs, utc_offset_seconds):
        records = []
        for mesg in record_mesgs:
            lat = mesg.get('position_lat')
            lon = mesg.get('position_long')
            if lat is None or lon is None or lat == INVALID_LAT_LON or lon == INVALID_LAT_LON:
                continue

            altitude = mesg.get('enhanced_altitude', mesg.get('altitude'))

            records.append({
                'lat': lat * SEMICIRCLE_TO_DEGREE,
                'lng': lon * SEMICIRCLE_TO_DEGREE,
                'time': cls._to_local_iso(mesg.get('timestamp'), utc_offset_seconds),
                'ele': altitude,
                'device_distance': mesg.get('distance'),
            })

        return records

    @classmethod
    def _extract_heart_rate_from_messages(cls, record_mesgs):
        # (UTC datetime, bpm) for every record message with a heart rate -
        # including those without a position (e.g. before the GPS fix), so
        # a GPS record lacking one of its own can be matched to a nearby
        # reading (see add_heart_rate). 255 is FIT's "invalid" uint8.
        return [(mesg.get('timestamp'), mesg.get('heart_rate'))
                for mesg in record_mesgs
                if mesg.get('heart_rate') not in (None, 0, 255)]

    @classmethod
    def _extract_pauses_from_messages(cls, event_mesgs, utc_offset_seconds):
        # Pairs up timer stop/start "event" messages into pause intervals.
        # A file can auto-pause and resume any number of times; each stop
        # is matched with the next start that follows it.
        pauses = []
        pause_start = None

        for mesg in event_mesgs:
            if mesg.get('event') != 'timer':
                continue

            timestamp = mesg.get('timestamp')
            event_type = mesg.get('event_type')
            if timestamp is None:
                continue

            if pause_start is None and event_type in ('stop', 'stop_all'):
                pause_start = timestamp
            elif pause_start is not None and event_type == 'start':
                pauses.append({
                    'start': cls._to_local_iso(pause_start, utc_offset_seconds),
                    'end': cls._to_local_iso(timestamp, utc_offset_seconds),
                })
                pause_start = None

        return pauses

    @classmethod
    def _elevation(cls, leg, records):
        ascent = leg['session'].get('total_ascent')
        descent = leg['session'].get('total_descent')
        if ascent is not None and descent is not None:
            return {'ascent': ascent, 'descent': descent}

        # Fallback for files without a session summary.
        return cls.elevation_from_records(records)

    @classmethod
    def _session_start(cls, session, record_mesgs):
        # Returns (start_time, start_lat, start_lng) - raw FIT values (a UTC
        # datetime, semicircle ints) - preferring the session summary,
        # falling back to the first GPS-carrying record for files whose
        # session summary is missing or incomplete.
        start_time = session.get('start_time')
        start_lat = session.get('start_position_lat')
        start_lng = session.get('start_position_long')

        if start_time is None or start_lat is None or start_lng is None:
            for mesg in record_mesgs:
                lat = mesg.get('position_lat')
                lon = mesg.get('position_long')
                if lat is not None and lon is not None and lat != INVALID_LAT_LON and lon != INVALID_LAT_LON:
                    start_time = start_time if start_time is not None else mesg.get('timestamp')
                    start_lat = start_lat if start_lat is not None else lat
                    start_lng = start_lng if start_lng is not None else lon
                    break

        return start_time, start_lat, start_lng
