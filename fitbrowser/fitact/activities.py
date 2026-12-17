"""The base classes shared by every way of loading activities:

- Activities: the container of activities, keyed by start timestamp, that
  every class in this package derives from. Its subclasses implement
  summarize_activity, extract_records, extract_pauses and
  extract_elevation; it provides list_activities, __iter__/__len__/
  __contains__/__getitem__ and the helpers they share.
- Activity: one activity in an Activities container, as a (container,
  timestamp) pair.
- ActivityIterator: iterates over the Activity objects of a container.
- MergedActivities: combines several Activities instances (of any kind)
  into one timeline.
"""

import bisect
from datetime import datetime, timedelta

if __package__ == "fitbrowser.fitact":
    from ..fitutils import Calendar, haversine_m
else:
    from fitutils import Calendar, haversine_m


# FIT "sport" enum values this app has a specific label for; anything else
# (walking, hiking, generic, ...) is reported as the generic "moving".
KNOWN_SPORTS = {'running', 'cycling', 'swimming'}


class Activity:
    """Wraps one activity from an Activities container (FitActivity,
    ZippedActivities, ...) as a (container, timestamp) pair, so callers
    don't have to keep re-passing the timestamp themselves. Each method
    delegates to the container's equivalent method for this timestamp.

    summary() and records() are computed on first use and cached in this
    Activity object, so calling them again is free. They return the cached
    dict/list itself, not a copy - callers must not modify it.
    """

    def __init__(self, container, timestamp):
        self.container = container
        self.timestamp = timestamp
        self._summary = None
        self._records = None
        self._keys = {}  # 'distance_m'/'duration_s' -> list of that field over records()

    def time(self):
        """This activity's start timestamp (a datetime)."""
        return self.timestamp

    def summary(self):
        """The container's summarize_activity() dict for this activity:
        id, timestamp, sport, distance_m, duration_s, start_lat, start_lng,
        ascent, descent. Cached after the first call.
        """
        if self._summary is None:
            self._summary = self.container.summarize_activity(self.timestamp)
        return self._summary

    def records(self):
        """GPS records for this activity: a list of {lat, lng, time, ele,
        heart_rate, distance_m, duration_s}.
        Cached after the first call.
        """
        if self._records is None:
            self._records = self.container.extract_records(self.timestamp)
        return self._records

    def has_elevation_data(self):
        """Whether at least one of records() has both an elevation (ele)
        and a distance (distance_m) - exactly what an elevation profile
        needs: fitelevation.elevation_profile_svg raises ValueError for
        this activity if and only if this is False.
        """
        return any(record.get('ele') is not None and record.get('distance_m') is not None
                   for record in self.records())

    def pauses(self):
        return self.container.extract_pauses(self.timestamp)

    def distance_to_record(self, distance_m):
        """A record synthesized at exactly distance_m meters from the start:
        {lat, lng, time, ele, heart_rate, distance_m, duration_s}, linearly
        interpolated between the records just before and just after that
        distance (see _interpolate_record). None if the activity has no records or
        distance_m is outside 0 .. the last record's distance_m.
        """
        return self._interpolate_record('distance_m', distance_m)

    def duration_to_record(self, duration_s):
        """A record synthesized at exactly duration_s seconds into the
        activity (pause-excluding, like the records' duration_s): {lat, lng,
        time, ele, heart_rate, distance_m, duration_s}, linearly interpolated
        between the records just before and just after that duration (see
        _interpolate_record). None if the activity has no records or
        duration_s is outside 0 .. the last record's duration_s.
        """
        return self._interpolate_record('duration_s', duration_s)

    def distance_to_index(self, distance_m):
        """Index into records() of the first record whose distance_m is
        exactly distance_m or the smallest one larger than it. 0 for a
        distance_m at or before the start; None if the activity has no
        records or distance_m is beyond the last record's distance_m.
        """
        return self._index_of('distance_m', distance_m)

    def duration_to_index(self, duration_s):
        """Index into records() of the first record whose duration_s is
        exactly duration_s or the smallest one larger than it (like
        distance_to_index, for the pause-excluding duration). None if the
        activity has no records or duration_s is beyond the last record's
        duration_s.
        """
        return self._index_of('duration_s', duration_s)

    def average_heart_rate(self, start_index, end_index):
        """Mean heart_rate (bpm, a float) over records()[start_index:
        end_index] - start_index included, end_index excluded, e.g. (0, 10)
        averages records 0 through 9. Records without a heart_rate (None)
        are left out; None if no record in the range has one. Indices
        follow Python slicing, so an end_index past the last record just
        means "to the end", and end_index <= start_index gives None.
        """
        rates = [record['heart_rate'] for record in self.records()[start_index:end_index]
                 if record.get('heart_rate') is not None]
        return sum(rates) / len(rates) if rates else None

    def _index_of(self, key, value):
        # Both distance_m and duration_s are non-decreasing along the
        # records, so the first record reaching value is found by binary
        # search (on a plateau - standing still, a pause - the first
        # record of it).
        records = self.records()
        if not records or value > records[-1][key]:
            return None
        if key not in self._keys:
            self._keys[key] = [record[key] for record in records]
        return bisect.bisect_left(self._keys[key], value)

    def _interpolate_record(self, key, value):
        # Both distance_m and duration_s are non-decreasing along the
        # records, so the bracketing pair is found by binary search. Either
        # can stay constant over several records (standing still; a pause),
        # in which case a value on such a plateau resolves to the first
        # record reaching it. lat/lng/ele/time and the other cumulative
        # field are interpolated linearly - fine over the few meters
        # between consecutive GPS points - heart_rate too, rounded to an
        # int. ele, heart_rate or time is None if it is None on either side.
        records = self.records()
        if not records or not (0 <= value <= records[-1][key]):
            return None

        if key not in self._keys:
            self._keys[key] = [record[key] for record in records]
        index = bisect.bisect_left(self._keys[key], value)
        after = records[index]
        if index == 0 or after[key] == value:
            return dict(after)
        before = records[index - 1]

        fraction = (value - before[key]) / (after[key] - before[key])

        def lerp(a, b):
            return None if a is None or b is None else a + (b - a) * fraction

        time = None
        if before['time'] is not None and after['time'] is not None:
            t0, t1 = datetime.fromisoformat(before['time']), datetime.fromisoformat(after['time'])
            time = (t0 + (t1 - t0) * fraction).isoformat()

        heart_rate = lerp(before.get('heart_rate'), after.get('heart_rate'))

        record = {
            'lat': lerp(before['lat'], after['lat']),
            'lng': lerp(before['lng'], after['lng']),
            'time': time,
            'ele': lerp(before['ele'], after['ele']),
            'heart_rate': round(heart_rate) if heart_rate is not None else None,
            'distance_m': lerp(before['distance_m'], after['distance_m']),
            'duration_s': lerp(before['duration_s'], after['duration_s']),
        }
        record[key] = value  # exactly as asked, free of rounding
        return record


class ActivityIterator:
    """Iterates over a FitActivity/TcxActivities/...
    container's activities in chronological order. Each __next__ call
    returns the next activity as an Activity object (a container/timestamp
    pair - see above).

    The same iterator class is shared by all three container classes (each
    gets it via its own __iter__); it only relies on list_activities(),
    which all three already return in chronological order, so there's
    nothing format-specific to know here.
    """

    def __init__(self, container):
        self._container = container
        self._timestamps = iter(container.list_activities())

    def __iter__(self):
        return self

    def __next__(self):
        return Activity(self._container, next(self._timestamps))


class Activities:
    """Base class for FitActivity/TcxActivities/...,
    providing everything about iterating/indexing over a container's
    activities - list_activities, __iter__, __len__, __contains__,
    __getitem__ - since activities are identified and ordered purely by
    their start timestamp, which is the same for all three formats.

    A subclass parses/loads its activities however is appropriate for its
    own format, then calls Activities.__init__ with the resulting list of
    start timestamps in chronological order. That list is stored as-is and
    doesn't change afterward - a subclass still needs its own way to look
    an activity itself up by timestamp (e.g. a dict), this base class only
    knows about their ordering/count/position.
    """

    # add_cumulative_fields only scales a record series to match a stored
    # total if that changes it by at most this fraction (see there).
    MAX_SCALE_DEVIATION = 0.05

    # A gap of at least this many seconds between consecutive records is
    # taken as a pause in formats that don't record pauses themselves
    # (GPX, TCX - see pauses_from_gaps); and a first GPS record at least
    # this long after an activity's recorded start means recording began
    # before the device had a GPS fix (see late_gps_start), a last one this
    # long before its recorded end that the GPS signal was lost before
    # recording ended (see early_gps_end). Devices record
    # a point every 1-10 s or so while moving; gaps of 60 s or more are rare
    # and, checked against real files, are pauses.
    PAUSE_GAP_S = 60

    # ... unless the device's own distance advanced at least this fast
    # (m/s) across the gap: then the device was still recording, only
    # without GPS - a dropout while moving, not a pause.
    PAUSE_MAX_SPEED_MPS = 0.5

    # add_heart_rate interpolates between the two heart rate samples around
    # a record if they are at most this many seconds apart; otherwise (or
    # before the first/after the last sample) it takes the nearest sample
    # if that is at most HEART_RATE_TOLERANCE_S away, else None.
    HEART_RATE_MAX_GAP_S = 60
    HEART_RATE_TOLERANCE_S = 5

    def __init__(self, timestamps):
        self._calendar = Calendar()
        self._timestamps = timestamps
        for timestamp in timestamps:
            self._calendar.add(timestamp)

    @property
    def calendar(self):
        return self._calendar

    def list_activities(self):
        """Every activity's start timestamp (a datetime), in chronological
        order - used as that activity's identifier by summarize_activity/
        extract_records/extract_pauses/extract_elevation.
        """
        return self._timestamps

    def __iter__(self):
        return ActivityIterator(self)

    def __len__(self):
        return len(self._timestamps)

    def __contains__(self, key):
        """key can be an int (0-based position, chronological order) or a
        datetime - in which case this returns whether an activity starts at
        exactly that timestamp.
        """
        if isinstance(key, datetime):
            return key in self._timestamps
        return 0 <= key < len(self._timestamps)

    def __getitem__(self, key):
        """The Activity at position key (0-based, chronological order) if
        key is an int, or the Activity starting at key (a datetime) if key
        is a datetime - raising KeyError if no activity starts exactly then.
        """
        if isinstance(key, datetime):
            if key not in self:
                raise KeyError(key)
            return Activity(self, key)
        return Activity(self, self._timestamps[key])

    def findByTimestamp(self, when):
        """Index (0-based, chronological order) of the first activity whose
        start timestamp is equal to or later than when, or -1 if every
        activity starts earlier.

        when: a date or a datetime, compared as in ActivitiesFilteredByDate
        - a date against each activity's local start date (so any activity
        starting on that day matches), a naive datetime against its local
        wall-clock start time, a timezone-aware one as an exact instant.
        """
        for index, timestamp in enumerate(self._timestamps):
            if self.compare_timestamp(timestamp, when) >= 0:
                return index
        return -1

    def findByLocation(self, lat, lng, distance_km, starting_index=0):
        """Index (0-based, chronological order) of the first activity, at
        or after starting_index, whose start location lies within
        distance_km kilometers (great-circle distance) of lat/lng (degrees),
        or -1 if there is none. Activities with no known start location
        (e.g. GPS-less ones) never match.
        """
        max_distance_m = distance_km * 1000
        for index in range(max(starting_index, 0), len(self._timestamps)):
            location = self.start_location(self, self._timestamps[index])
            if location is not None and haversine_m(lat, lng, *location) <= max_distance_m:
                return index
        return -1

    @staticmethod
    def start_location(activities, timestamp):
        """(start_lat, start_lng) of an activity in activities, in degrees -
        or None if it has no known start location (e.g. a GPS-less one).
        """
        summary = activities.summarize_activity(timestamp)
        start_lat, start_lng = summary['start_lat'], summary['start_lng']
        if start_lat is None or start_lng is None:
            return None
        return start_lat, start_lng

    @staticmethod
    def compare_timestamp(timestamp, bound):
        """-1/0/1 as timestamp (an activity's start time, a timezone-aware
        datetime) is before/at/after bound - a date (compared against
        timestamp's local date), a naive datetime (against its local
        wall-clock time) or a timezone-aware datetime (as an exact instant).
        """
        # datetime is a subclass of date, so it has to be checked first.
        if isinstance(bound, datetime):
            if bound.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=None)
        else:
            timestamp = timestamp.date()
        return (timestamp > bound) - (timestamp < bound)

    @classmethod
    def elevation_from_records(cls, records, threshold_m=3.0):
        """Total ascent/descent in meters, estimated from altitude readings.
        Used as a fallback when a source file has no device-reported
        ascent/descent summary of its own.

        Raw altitude readings jitter by a few meters from sample to sample
        even on flat ground, so naively summing every up/down tick between
        consecutive points wildly overcounts - checked against real FIT
        files' own device-reported ascent/descent, that naive sum overshot
        by 50-60%. Instead, this only counts a move once it has accumulated
        to at least threshold_m away from the last confirmed elevation;
        once counted, that point becomes the new reference to measure the
        next move from. This "hysteresis" filter is a standard way to
        reject noise in elevation-gain calculations - the 3m default
        matches the noise floor of typical consumer barometric altimeters,
        and tracks real device-reported totals much more closely than any
        fixed per-step threshold on raw deltas does.

        records: iterable of dicts with an 'ele' key (meters, or None).
        """
        ascent = descent = 0.0
        reference = None

        for record in records:
            ele = record.get('ele')
            if ele is None:
                continue
            if reference is None:
                reference = ele
                continue

            delta = ele - reference
            if delta >= threshold_m:
                ascent += delta
                reference = ele
            elif delta <= -threshold_m:
                descent += -delta
                reference = ele

        return {'ascent': ascent, 'descent': descent}

    @classmethod
    def distance_from_records(cls, records):
        """Total distance in meters along a track, summing great-circle
        (haversine) distances between consecutive points - or None for a
        track with no points. Used as a fallback when a source file has no
        stored distance of its own; checked against SportTracks' own stored
        totals, this lands within about 1% of them.

        records: sequence of dicts with 'lat'/'lng' keys (degrees).
        """
        if not records:
            return None

        distance = 0.0
        for prev, cur in zip(records, records[1:]):
            distance += haversine_m(prev['lat'], prev['lng'], cur['lat'], cur['lng'])

        return distance

    @classmethod
    def add_cumulative_fields(cls, records, pauses, total_distance_m=None, total_duration_s=None):
        """Add 'distance_m' and 'duration_s' to each record (in place), both
        cumulative from the start of the activity: 0 at the first record,
        the activity's totals at the last. Returns records.

        records: list of dicts with 'lat'/'lng' (degrees), 'time' (ISO 8601
        string), and optionally 'device_distance' - a cumulative distance
        in meters recorded by the device itself (FIT record distance, TCX
        DistanceMeters). Where present, a record's distance is the device's
        own, relative to the first record's; elsewhere (and for records
        lacking it) it's the haversine distance from the previous record
        added on. 'device_distance' is removed from each record afterward.
        pauses: list of {start, end} (ISO 8601 strings). Neither value
        increases during a pause: duration_s is time since the first
        record, not counting time spent in these pauses, and any distance
        between two records is only counted for the part of the time
        between them that wasn't paused - so the distance from the last
        record before a pause to the first record after it (moving to a
        different place while paused) is not counted at all.
        total_distance_m/total_duration_s: the activity's totals from its
        summary, if known. When given, distance_m/duration_s are scaled so
        the last record's values equal them exactly - e.g. a computed
        haversine distance is typically within ~1% of a device's total.
        But if that would change them by more than MAX_SCALE_DEVIATION
        (5%), the stored total evidently doesn't describe this track (GPS
        gaps, totals edited by hand, ...), so that series is left
        unscaled and its last value then differs from the total.
        """
        if not records:
            return records

        pause_ranges = sorted(
            (datetime.fromisoformat(p['start']), datetime.fromisoformat(p['end'])) for p in pauses)

        def paused_before(time):
            return sum(max(0.0, (min(time, end) - start).total_seconds())
                       for start, end in pause_ranges if start < time)

        first_time = next((datetime.fromisoformat(r['time']) for r in records if r.get('time')), None)
        distance = duration = 0.0
        prev = prev_time = prev_paused = max_device = None

        for record in records:
            device = record.pop('device_distance', None)
            time = datetime.fromisoformat(record['time']) if record.get('time') else None
            paused = paused_before(time) if time is not None else None

            if prev is not None:
                # The fraction of the time since the previous record that
                # wasn't paused - 1 if either record has no time.
                moving = 1.0
                if time is not None and prev_time is not None:
                    elapsed = (time - prev_time).total_seconds()
                    if elapsed > 0:
                        moving = max(0.0, 1.0 - (paused - prev_paused) / elapsed)
                if device is not None and max_device is not None:
                    step = max(0.0, device - max_device)
                else:
                    step = haversine_m(prev['lat'], prev['lng'], record['lat'], record['lng'])
                distance += step * moving

            if time is not None and first_time is not None:
                duration = max(duration, (time - first_time).total_seconds() - paused)
            if device is not None:
                max_device = device if max_device is None else max(max_device, device)
            record['distance_m'] = distance
            record['duration_s'] = duration
            prev = record
            if time is not None:
                prev_time, prev_paused = time, paused

        for key, total in (('distance_m', total_distance_m), ('duration_s', total_duration_s)):
            last = records[-1][key]
            if total is not None and last > 0:
                factor = total / last
                if abs(factor - 1) > cls.MAX_SCALE_DEVIATION:
                    continue
                for record in records:
                    record[key] *= factor

        return records

    @classmethod
    def add_heart_rate(cls, records, samples):
        """Add 'heart_rate' (beats per minute, an int, or None) to each
        record (in place), matched by time against samples. Returns records.

        samples: (datetime, bpm) pairs, in any order - the activity's heart
        rate readings, which needn't coincide with its GPS records (a FIT/
        TCX device can log heart rate without a position, a logbook keeps a
        separate heart rate track, and Apple Health a separate series of
        readings). Readings of None or 0 (no reading) are ignored.
        A record at exactly a sample's time takes its value; one between two
        samples at most HEART_RATE_MAX_GAP_S apart is interpolated linearly
        between them; otherwise it takes the nearest sample if that is at
        most HEART_RATE_TOLERANCE_S away. Anything else - including every
        record of an activity without heart rate data - gets None.
        """
        samples = sorted((time, bpm) for time, bpm in samples if time is not None and bpm)
        times = [time for time, _ in samples]
        for record in records:
            time = datetime.fromisoformat(record['time']) if record.get('time') and samples else None
            record['heart_rate'] = cls._heart_rate_at(times, samples, time) if time is not None else None
        return records

    @classmethod
    def _heart_rate_at(cls, times, samples, time):
        index = bisect.bisect_left(times, time)
        before = samples[index - 1] if index > 0 else None
        after = samples[index] if index < len(samples) else None
        if after is not None and after[0] == time:
            return after[1]
        if before is not None and after is not None:
            gap = (after[0] - before[0]).total_seconds()
            if gap <= cls.HEART_RATE_MAX_GAP_S:
                fraction = (time - before[0]).total_seconds() / gap
                return round(before[1] + (after[1] - before[1]) * fraction)
        nearest = min((s for s in (before, after) if s is not None),
                      key=lambda s: abs((s[0] - time).total_seconds()), default=None)
        if nearest is not None and abs((nearest[0] - time).total_seconds()) <= cls.HEART_RATE_TOLERANCE_S:
            return nearest[1]
        return None

    @classmethod
    def pauses_from_gaps(cls, times, device_distances=None):
        """Synthesized pause intervals for a format that doesn't record
        pauses: one {start, end} (ISO 8601 strings) for each gap of at least
        PAUSE_GAP_S seconds between consecutive times (datetimes, in track
        order), from the time before the gap to the time after it.

        device_distances: optionally, the device's own cumulative distance
        (meters, or None) at each of those times. A gap across which it
        advanced at PAUSE_MAX_SPEED_MPS or more is a GPS dropout while
        moving, not a pause, and is skipped.
        """
        if device_distances is None:
            device_distances = [None] * len(times)
        pauses = []
        for (prev, d0), (cur, d1) in zip(zip(times, device_distances), list(zip(times, device_distances))[1:]):
            gap = (cur - prev).total_seconds()
            if gap < cls.PAUSE_GAP_S:
                continue
            if d0 is not None and d1 is not None and (d1 - d0) / gap >= cls.PAUSE_MAX_SPEED_MPS:
                continue
            pauses.append({'start': prev.isoformat(), 'end': cur.isoformat()})
        return pauses

    @classmethod
    def late_gps_start(cls, start_time, records):
        """Whether recording started before the device had a GPS fix: the
        first record (a dict with an ISO 8601 'time') comes at least
        PAUSE_GAP_S seconds after the activity's recorded start_time (a
        datetime).
        """
        if start_time is None or not records or not records[0].get('time'):
            return False
        first = datetime.fromisoformat(records[0]['time'])
        return (first - start_time).total_seconds() >= cls.PAUSE_GAP_S

    @classmethod
    def early_gps_end(cls, start_time, records, pauses, total_duration_s):
        """Whether the GPS signal was lost before recording ended: the
        activity's recorded end - start_time (a datetime) plus its stored
        total_duration_s (seconds, excluding pauses) plus its pauses
        ({start, end} ISO 8601 strings) - comes at least PAUSE_GAP_S
        seconds after the last record's ISO 8601 'time'.
        """
        if start_time is None or total_duration_s is None or not records or not records[-1].get('time'):
            return False
        paused = sum((datetime.fromisoformat(p['end']) - datetime.fromisoformat(p['start'])).total_seconds()
                     for p in pauses)
        recorded_end = start_time + timedelta(seconds=total_duration_s + paused)
        last = datetime.fromisoformat(records[-1]['time'])
        return (recorded_end - last).total_seconds() >= cls.PAUSE_GAP_S

    @classmethod
    def stored_totals(cls, start_time, records, pauses, total_distance_m, total_duration_s):
        """(total_distance_m, total_duration_s) as stored in the file for
        an activity - or (None, None) if they cover more than its GPS track
        does, because recording started before the device had a GPS fix
        (late_gps_start) or the GPS signal was lost before recording ended
        (early_gps_end). The activity's totals are then the track's own:
        its last record's distance_m/duration_s.
        records: the activity's records (dicts with an ISO 8601 'time');
        pauses: its pauses ({start, end} ISO 8601 strings); start_time: its
        recorded start (a datetime).
        """
        if (cls.late_gps_start(start_time, records)
                or cls.early_gps_end(start_time, records, pauses, total_duration_s)):
            return None, None
        return total_distance_m, total_duration_s

    @classmethod
    def parse_timestamp(cls, text):
        """Parse a timestamp string (e.g. from the command line) into a
        datetime, for use with summarize_activity/extract_records/etc.
        Accepts a trailing "Z" or an explicit numeric UTC offset.
        """
        return datetime.fromisoformat(text.replace('Z', '+00:00'))


class MergedActivities(Activities):
    """Merges several Activities instances (of any kind - FitActivity,
    ZippedActivities, TcxActivities, even another MergedActivities) into
    a single combined timeline. Public API mirrors the other three classes:
    list_activities, summarize_activity, extract_records, extract_pauses,
    extract_elevation (plus __iter__/__len__/__contains__/__getitem__, from
    the shared Activities base class). The four per-activity methods take
    one of the timestamps list_activities() returns; passing anything else
    raises KeyError.
    """

    def __init__(self, activities_list):
        """activities_list: a list of Activities instances to merge into
        one timeline - typically one per source file. Nothing is copied,
        this just indexes into the instances given.
        """
        self.activities_list = activities_list
        self._activity_index = {}  # start time (datetime) -> index into activities_list

        for index, activities in enumerate(activities_list):
            for timestamp in activities.list_activities():
                if timestamp in self._activity_index:
                    continue  # duplicate timestamp across sources: keep the first, ignore the rest
                self._activity_index[timestamp] = index

        super().__init__(sorted(self._activity_index.keys()))

    # --- per-activity access, given a timestamp -----------------------

    def summarize_activity(self, timestamp):
        return self.activities_list[self._activity_index[timestamp]].summarize_activity(timestamp)

    def extract_records(self, timestamp):
        return self.activities_list[self._activity_index[timestamp]].extract_records(timestamp)

    def extract_pauses(self, timestamp):
        return self.activities_list[self._activity_index[timestamp]].extract_pauses(timestamp)

    def extract_elevation(self, timestamp):
        return self.activities_list[self._activity_index[timestamp]].extract_elevation(timestamp)
