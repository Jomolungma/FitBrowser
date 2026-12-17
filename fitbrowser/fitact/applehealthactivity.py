"""AppleHealthActivity: loads a single workout route .gpx file from an
Apple Health export and exposes it as one activity (like FitActivity).
"""

import os
import re
import bisect
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from .activities import Activities, Activity


class AppleHealthActivity(Activities):
    """Loads a single workout route .gpx file from an Apple Health export
    (the files under its workout-routes/ directory) - from a path or an
    already-open binary stream - and exposes it as one activity. Public API
    mirrors FitActivity: list_activities, summarize_activity,
    extract_records, extract_pauses, extract_elevation (plus __iter__/
    __len__/__contains__/__getitem__, from the shared Activities base
    class). list_activities returns at most one timestamp, and the timestamp
    argument to the four per-activity methods must match it.

    Such a GPX file is just one <trk> of <trkpt>s (lat/lon, <ele>, UTC
    <time>, plus speed/course/accuracy extensions) - no sport, distance,
    duration, ascent or pause information. So:
    - sport is "moving" unless the track has a GPX <type> naming a known
      sport (Apple's export never writes one);
    - ascent/descent are computed from the track
      (Activities.elevation_from_records);
    - pauses are inferred from gaps in the track of at least
      PAUSE_GAP_S seconds, since Apple stops recording points while a
      workout is paused;
    - distance and duration (elapsed time from first to last point, minus
      pauses) are the last record's cumulative distance_m/duration_s;
    - heart rate comes from the export's export.xml (its heart rate
      <Record>s during the route), when that is at hand - see __init__.

    Times in the file are UTC, but Apple names each file after the
    workout's end in the phone's local time, e.g. "route_2026-09-29_3.03pm.gpx"
    for a track ending at 13:03:24Z in Munich (UTC+2). The UTC offset is
    recovered from that difference (rounded to 15 minutes), so - like FIT -
    times are converted to local time. If the name doesn't follow that
    pattern (or the result is implausible), times stay in UTC.
    """

    NS = {'gpx': 'http://www.topografix.com/GPX/1/1'}

    # GPX <type> values (lowercased) this app has a specific label for.
    SPORT_MAP = {'running': 'running', 'run': 'running', 'cycling': 'cycling', 'biking': 'cycling'}

    FILENAME_RE = re.compile(r'(\d{4})-(\d{2})-(\d{2})_(\d{1,2})\.(\d{2})\s*([ap]m)', re.IGNORECASE)

    HEART_RATE_TYPE = 'HKQuantityTypeIdentifierHeartRate'

    # Parsed heart rate series of export XML files, by absolute path, so a
    # folder of routes reads its export only once (see _find_heart_rate).
    _export_cache = {}

    def __init__(self, source, name=None, heart_rate=None, callback=None):
        """source: a path (str/os.PathLike) to a .gpx file, or an
        already-open file object (e.g. a zipfile.ZipExtFile).
        name: identifier for this activity (summarize_activity's 'id', and
        used in error messages, and to recover the UTC offset); defaults to
        the path, or to the stream's own `name` attribute if it has one.
        heart_rate: the export's heart rate readings, as returned by
        read_heart_rate - the route file itself has none. If not given and
        source is a path, the export XML is looked for in the route's own
        folder and the one above it (Apple's export puts the routes in a
        workout-routes/ subfolder next to export.xml); without one, every
        record's heart_rate is None.
        callback: if not None, called with the Activity once it has been
        loaded (not called if the route has no points).
        """
        if isinstance(source, (str, os.PathLike)):
            self.name = name if name is not None else str(source)
            if heart_rate is None:
                heart_rate = self._find_heart_rate(source)
        else:
            self.name = name if name is not None else getattr(source, 'name', None)

        root = ET.parse(source).getroot()
        trk = root.find('gpx:trk', self.NS)
        sport_text = self._child_text(trk, 'type') if trk is not None else None
        self.sport = self.SPORT_MAP.get((sport_text or '').strip().lower(), 'moving')

        points = []  # (UTC datetime, lat, lng, ele)
        for trkpt in root.iterfind('gpx:trk/gpx:trkseg/gpx:trkpt', self.NS):
            time_text = self._child_text(trkpt, 'time')
            lat, lng = trkpt.get('lat'), trkpt.get('lon')
            if time_text is None or lat is None or lng is None:
                continue
            ele = self._child_text(trkpt, 'ele')
            points.append((self.parse_timestamp(time_text), float(lat), float(lng),
                           float(ele) if ele is not None else None))
        points.sort(key=lambda p: p[0])

        self.utc_offset_seconds = self._utc_offset_from_name(self.name, points[-1][0]) if points else 0
        local_tz = timezone(timedelta(seconds=self.utc_offset_seconds))
        self._points = [(time.astimezone(local_tz), lat, lng, ele) for time, lat, lng, ele in points]

        self.start_time = self._points[0][0] if self._points else None
        self.start_lat = self._points[0][1] if self._points else None
        self.start_lng = self._points[0][2] if self._points else None

        # Keep only the readings during the route (plus a margin for
        # add_heart_rate's matching) - an export spans years.
        self._heart_rate = []
        if heart_rate and self._points:
            margin = timedelta(seconds=self.HEART_RATE_MAX_GAP_S)
            times = [time for time, _ in heart_rate]
            first = bisect.bisect_left(times, self._points[0][0] - margin)
            last = bisect.bisect_right(times, self._points[-1][0] + margin)
            self._heart_rate = heart_rate[first:last]

        super().__init__([self.start_time] if self.start_time is not None else [])
        if callback is not None and self.start_time is not None:
            callback(Activity(self, self.start_time))

    def summarize_activity(self, timestamp):
        """Summary dict for this activity: id, timestamp, sport,
        distance_m, duration_s, start_lat, start_lng, ascent, descent
        (meters, as returned by extract_elevation).
        """
        self._check_timestamp(timestamp)
        # The file has no totals of its own: they are the last record's
        # cumulative distance and (pause-excluding) duration.
        records = self.extract_records(timestamp)
        elevation = self.elevation_from_records(records)

        return {
            'id': self.name,
            'timestamp': self.start_time,
            'sport': self.sport,
            'distance_m': records[-1]['distance_m'],
            'duration_s': records[-1]['duration_s'],
            'start_lat': self.start_lat,
            'start_lng': self.start_lng,
            'ascent': elevation['ascent'],
            'descent': elevation['descent'],
        }

    def extract_records(self, timestamp):
        """GPS records for this activity: a list of {lat, lng, time (ISO
        8601 string), ele, heart_rate, distance_m, duration_s} - the last two cumulative
        from the start (see Activities.add_cumulative_fields), computed from
        the track and its inferred pauses.
        """
        self._check_timestamp(timestamp)
        records = [{'lat': lat, 'lng': lng, 'time': time.isoformat(), 'ele': ele}
                   for time, lat, lng, ele in self._points]
        self.add_heart_rate(records, self._heart_rate)
        return self.add_cumulative_fields(records, self.extract_pauses(timestamp))

    def extract_pauses(self, timestamp):
        """Pause intervals for this activity: a list of {start, end} (ISO
        8601 strings), inferred from gaps of at least PAUSE_GAP_S seconds
        between consecutive track points.
        """
        self._check_timestamp(timestamp)
        return self.pauses_from_gaps([point[0] for point in self._points])

    def extract_elevation(self, timestamp):
        """{ascent, descent} in meters for this activity, estimated from its
        GPS records - the GPX file has no ascent/descent summary.
        """
        return self.elevation_from_records(self.extract_records(timestamp))

    def _check_timestamp(self, timestamp):
        if self.start_time is None or self.start_time != timestamp:
            available = self.start_time.isoformat() if self.start_time is not None else '(none)'
            raise ValueError(f'No activity in {self.name} starts at {timestamp.isoformat()}. Available: {available}')

    # --- heart rate from the Apple Health export ------------------------

    @classmethod
    def read_heart_rate(cls, source):
        """Every heart rate reading in an Apple Health export XML file
        (export.xml - <HealthData> with <Record type=
        "HKQuantityTypeIdentifierHeartRate" startDate=... value=...>
        elements), as a list of (datetime, bpm int) sorted by time. Returns
        None if source isn't a <HealthData> document (or isn't XML at all).
        source: a path or an open binary stream. The file is streamed, not
        loaded whole - a full export can be gigabytes.
        """
        samples = []
        try:
            context = ET.iterparse(source, events=('start', 'end'))
            _, root = next(context)
            if root.tag != 'HealthData':
                return None
            depth = 1  # inside root
            for event, elem in context:
                if event == 'start':
                    depth += 1
                    continue
                depth -= 1
                if depth != 1:
                    continue  # only look at (and free) the root's direct children
                if elem.tag == 'Record' and elem.get('type') == cls.HEART_RATE_TYPE:
                    try:
                        time = datetime.strptime(elem.get('startDate'), '%Y-%m-%d %H:%M:%S %z')
                        samples.append((time, round(float(elem.get('value')))))
                    except (TypeError, ValueError):
                        pass
                root.clear()
        except (ET.ParseError, StopIteration):
            return None
        samples.sort(key=lambda sample: sample[0])
        return samples

    @classmethod
    def _find_heart_rate(cls, gpx_path):
        # The heart rate readings of the first Apple Health export XML in
        # the route's folder or its parent folder - None if there is none.
        route_dir = os.path.dirname(os.path.abspath(gpx_path))
        for folder in (route_dir, os.path.dirname(route_dir)):
            try:
                names = sorted(os.listdir(folder))
            except OSError:
                continue
            for name in names:
                if not name.lower().endswith('.xml'):
                    continue
                path = os.path.join(folder, name)
                if path not in cls._export_cache:
                    cls._export_cache[path] = cls.read_heart_rate(path)
                if cls._export_cache[path] is not None:
                    return cls._export_cache[path]
        return None

    # --- GPX parsing (private) ------------------------------------------

    @classmethod
    def _child_text(cls, elem, tag):
        child = elem.find(f'gpx:{tag}', cls.NS)
        return child.text if child is not None and child.text is not None else None

    @classmethod
    def _utc_offset_from_name(cls, name, end_time_utc):
        # The file name holds the track's end in local time, to the minute
        # (see the class docstring); its difference from the last point's
        # UTC time, rounded to 15 minutes, is the UTC offset. Returns 0 if
        # the name doesn't match, or the offset isn't a plausible one.
        match = cls.FILENAME_RE.search(os.path.basename(name or ''))
        if match is None:
            return 0
        year, month, day, hour, minute, ampm = match.groups()
        hour = int(hour) % 12 + (12 if ampm.lower() == 'pm' else 0)
        try:
            local_end = datetime(int(year), int(month), int(day), hour, int(minute), tzinfo=timezone.utc)
        except ValueError:
            return 0
        utc_end = end_time_utc.astimezone(timezone.utc).replace(second=0, microsecond=0)
        offset = round((local_end - utc_end).total_seconds() / 900) * 900
        return offset if abs(offset) <= 14 * 3600 else 0
