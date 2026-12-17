"""Logbook3Activities: loads a SportTracks 3 logbook (.logbook3) file and
gives access to each of its activities by start timestamp, with GPS tracks
decoded from each activity's binary <GPSRoute>.
"""

import os
import sys
import math
import base64
import struct
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from .activities import Activities, Activity


class Logbook3Activities(Activities):
    """Loads every activity in a SportTracks 3 logbook (.logbook3) file.
    Public API mirrors FitActivity/TcxActivities/...:
    list_activities, summarize_activity, extract_records, extract_pauses,
    extract_elevation (plus __iter__/__len__/__contains__/__getitem__, from
    the shared Activities base class). The four per-activity methods take
    one of the timestamps list_activities() returns; passing anything else
    raises KeyError.

    A logbook is XML, with one <Activity> element per activity under
    <Athlete>/<Activities>. Its totals are attributes on <Activity>; its GPS
    track is a binary, base64-encoded <GPSRoute>/<TrackData> (see
    _decode_gps_route). Unlike TCX, each activity records its own
    timeZoneUtcOffset, so - like FIT - times here are converted to the
    activity's local time zone. Activities without a <GPSRoute> (manually
    entered ones, treadmill runs, ...) are still listed, just with no
    records.
    """

    NS = {'st': 'urn:uuid:D0EB2ED5-49B6-44e3-B13C-CF15BE7DD7DD'}

    # SportTracks category names this app has a specific label for;
    # categories are user-defined, so anything else is reported as the
    # generic "moving", matching the FIT-side convention (see KNOWN_SPORTS).
    SPORT_MAP = {'Running': 'running', 'Cycling': 'cycling'}

    # <TrackData version="4"> timestamps count seconds from this epoch, UTC.
    TRACK_EPOCH = datetime(1990, 1, 1, tzinfo=timezone.utc)

    def __init__(self, source, name=None, callback=None):
        """Load and fully parse every activity in a .logbook3 file. Memory
        usage is not a concern - the whole file is parsed up front, GPS
        routes included.
        source: a path to a .logbook3 file, or an already-open file object
        (e.g. a zipfile.ZipExtFile).
        name: identifier for the file; defaults to the path, or to the
        stream's own `name` attribute if it has one.
        callback: if not None, called with each Activity as soon as it has
        been parsed (skipped/excluded activities are not reported).
        """
        # pylint: disable=duplicate-code
        self.name = name if name is not None else (
            str(source) if isinstance(source, (str, os.PathLike)) else getattr(source, 'name', None))
        tree = ET.parse(source)
        self._activities = {}  # start time (datetime) -> parsed activity dict
        for activity_elem in tree.getroot().iter(f'{{{self.NS["st"]}}}Activity'):
            activity_id = activity_elem.get('referenceId')
            try:
                activity = self._parse_activity(activity_elem)
            except Exception as err:
                print(f'warning: skipping activity {activity_id}: {err}', file=sys.stderr)
                continue
            start_time = activity['start_time']
            if start_time is None:
                print(f'warning: activity {activity_id} has no determinable start time, excluding it', file=sys.stderr)
                continue
            if start_time in self._activities:
                print(f'warning: activity {activity_id} starts at the same time as another one, excluding it', file=sys.stderr)
                continue
            self._activities[start_time] = activity
            if callback is not None:
                callback(Activity(self, start_time))

        super().__init__(sorted(self._activities.keys()))

    # --- per-activity access, given a timestamp -----------------------

    def summarize_activity(self, timestamp):
        """Summary dict for the activity starting at timestamp (a datetime,
        as returned by list_activities): id, timestamp, sport, distance_m,
        duration_s, start_lat, start_lng, ascent, descent (meters, as
        returned by extract_elevation).
        """
        activity = self._activities[timestamp]
        records = activity['records']
        first = records[0] if records else None
        total_distance_m, total_duration_s = self._totals(activity)
        if total_distance_m is None and total_duration_s is None and records:
            # incomplete track: the track's own totals - see stored_totals
            last = self.extract_records(timestamp)[-1]
            total_distance_m, total_duration_s = last['distance_m'], last['duration_s']
        elevation = self.extract_elevation(timestamp)

        # pylint: disable=duplicate-code
        return {
            'id': activity['id'],
            'timestamp': activity['start_time'],
            'sport': activity['sport'],
            'distance_m': total_distance_m,
            'duration_s': total_duration_s,
            'start_lat': first['lat'] if first else None,
            'start_lng': first['lng'] if first else None,
            'ascent': elevation['ascent'],
            'descent': elevation['descent'],
        }

    def extract_records(self, timestamp):
        """GPS records for the activity starting at timestamp (a datetime,
        as returned by list_activities): a list of {lat, lng, time (ISO 8601
        string), ele, heart_rate, distance_m, duration_s}, decoded from its <GPSRoute> -
        [] if it has none. distance_m/duration_s are cumulative from the
        start (see Activities.add_cumulative_fields), computed from the
        track and its <TimerPauses> (neither increasing during a pause),
        ending at the activity's totalDistance/totalTime - unless those
        cover more than the track does (Activities.stored_totals), in which
        case they aren't used.
        """
        activity = self._activities[timestamp]
        records = self.add_heart_rate([dict(record) for record in activity['records']], activity['heart_rate'])
        return self.add_cumulative_fields(records, activity['pauses'], *self._totals(activity))

    def _totals(self, activity):
        # (total_distance_m, total_duration_s) as stored - (None, None) if
        # they cover more than the track (see stored_totals).
        return self.stored_totals(activity['start_time'], activity['records'], activity['pauses'],
                                  activity['distance_m'], activity['duration_s'])

    def extract_pauses(self, timestamp):
        """Pause intervals for the activity starting at timestamp: a list of
        {start, end} (ISO 8601 strings), from its <TimerPauses>.
        """
        activity = self._activities[timestamp]
        return [dict(pause) for pause in activity['pauses']]

    def extract_elevation(self, timestamp):
        """{ascent, descent} in meters for the activity starting at
        timestamp, from its totalAscend/totalDescend attributes when
        present, otherwise estimated from its GPS records.
        """
        activity = self._activities[timestamp]
        if activity['elevation'] is not None:
            return dict(activity['elevation'])
        return self.elevation_from_records(activity['records'])

    # --- XML/track parsing (private) ------------------------------------

    @classmethod
    def _sport_for(cls, category_name):
        return cls.SPORT_MAP.get(category_name, 'moving')

    @staticmethod
    def _float_attr(elem, name):
        text = elem.get(name)
        return float(text) if text is not None else None

    @classmethod
    def _parse_activity(cls, activity_elem):
        # {'id', 'start_time', 'sport', 'distance_m', 'duration_s',
        #  'elevation', 'records', 'pauses', 'heart_rate'} - times already
        # converted to the activity's local time zone (heart_rate's are UTC
        # datetimes, which compare fine against them).
        offset_hours = cls._float_attr(activity_elem, 'timeZoneUtcOffset') or 0.0
        local_tz = timezone(timedelta(hours=offset_hours))

        start_text = activity_elem.get('startTime')
        start_time = cls.parse_timestamp(start_text).astimezone(local_tz) if start_text else None

        ascent = cls._float_attr(activity_elem, 'totalAscend')
        descent = cls._float_attr(activity_elem, 'totalDescend')
        # SportTracks stores the descent as a negative number.
        elevation = {'ascent': ascent, 'descent': abs(descent)} if ascent is not None and descent is not None else None

        track_data = activity_elem.find('st:GPSRoute/st:TrackData', cls.NS)
        records = []
        if track_data is not None and track_data.text:
            version = track_data.get('version')
            if version != '4':
                raise ValueError(f'unsupported GPSRoute TrackData version {version}')
            records = [
                {'lat': lat, 'lng': lng, 'time': time.astimezone(local_tz).isoformat(), 'ele': ele}
                for time, lat, lng, ele in cls._decode_gps_route(base64.b64decode(track_data.text))
            ]

        hr_data = activity_elem.find('st:HeartRateTrack/st:TrackData', cls.NS)
        heart_rate = []
        if hr_data is not None and hr_data.text:
            # Heart rate is secondary: if it can't be decoded, keep the
            # activity, just without it.
            try:
                version = hr_data.get('version')
                if version != '4':
                    raise ValueError(f'unsupported TrackData version {version}')
                heart_rate = list(cls._decode_heart_rate_track(base64.b64decode(hr_data.text)))
            except (ValueError, IndexError, struct.error) as err:
                print(f'warning: activity {activity_elem.get("referenceId")}: '
                      f'ignoring its heart rate track: {err}', file=sys.stderr)

        pauses = []
        for pause_elem in activity_elem.findall('st:TimerPauses/st:Pause', cls.NS):
            pause_start = cls.parse_timestamp(pause_elem.get('start')).astimezone(local_tz)
            pause_end = pause_start + timedelta(seconds=float(pause_elem.get('duration', 0)))
            pauses.append({'start': pause_start.isoformat(), 'end': pause_end.isoformat()})

        return {
            'id': activity_elem.get('referenceId'),
            'start_time': start_time,
            'sport': cls._sport_for(activity_elem.get('categoryName')),
            # A few GPS-tracked activities have no stored totalDistance at
            # all (SportTracks derives it from the track on the fly).
            'distance_m': cls._float_attr(activity_elem, 'totalDistance') or cls.distance_from_records(records),
            'duration_s': cls._float_attr(activity_elem, 'totalTime'),
            'elevation': elevation,
            'records': records,
            'pauses': pauses,
            'heart_rate': heart_rate,
        }

    @classmethod
    def _decode_heart_rate_track(cls, data):
        # Yields (time as UTC datetime, bpm) for each reading of a version 4
        # <HeartRateTrack>. After one leading byte (always 1 - presumably
        # bytes per value), the track is a sequence of blocks:
        #   int64  block start, seconds since TRACK_EPOCH (0 ends the track)
        #   uint8  number of readings in the block
        #   uint8  layout: 0 = per reading, uint8 seconds since block start
        #          then uint8 bpm; 1 = one uint8 bpm per second from the
        #          block start on (no offsets stored)
        # A bpm of 0 means no reading. (Reverse-engineered: this decodes
        # every heart rate track in a real logbook to exactly its end.)
        if not data or data[0] != 1:
            raise ValueError('unsupported HeartRateTrack layout')
        pos = 1
        while pos + 8 <= len(data):
            (block_start,) = struct.unpack_from('<q', data, pos)
            pos += 8
            if block_start == 0 or pos + 2 > len(data):
                break
            count, layout = data[pos], data[pos + 1]
            pos += 2
            block_time = cls.TRACK_EPOCH + timedelta(seconds=block_start)
            if layout == 0:
                readings = [(data[pos + 2 * i], data[pos + 2 * i + 1]) for i in range(count)]
                pos += 2 * count
            elif layout == 1:
                readings = list(enumerate(data[pos:pos + count]))
                pos += count
            else:
                raise ValueError(f'unsupported HeartRateTrack block layout {layout}')
            for offset, bpm in readings:
                if bpm:
                    yield block_time + timedelta(seconds=offset), bpm

    @classmethod
    def _decode_gps_route(cls, data):
        # Yields (time as UTC datetime, lat, lng, ele) for each point of a
        # version 4 <GPSRoute> track. The track is a sequence of blocks:
        #   int64  block start, seconds since TRACK_EPOCH (0 ends the track)
        #   uint8  number of points in the block
        #   per point: uint8 seconds since block start, then float32
        #              latitude, longitude, and elevation (meters; NaN if
        #              unknown)
        # all little-endian. A block spans at most 255 seconds, since each
        # point's offset from its block start must fit in one byte.
        pos = 0
        while pos + 8 <= len(data):
            (block_start,) = struct.unpack_from('<q', data, pos)
            pos += 8
            if block_start == 0:
                break
            count = data[pos]
            pos += 1
            block_time = cls.TRACK_EPOCH + timedelta(seconds=block_start)
            for _ in range(count):
                offset, lat, lng, ele = struct.unpack_from('<Bfff', data, pos)
                pos += 13
                if math.isnan(lat) or math.isnan(lng):
                    continue
                yield block_time + timedelta(seconds=offset), lat, lng, (None if math.isnan(ele) else ele)
