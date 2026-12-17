"""TcxActivities: loads a Garmin Training Center Database (.tcx) file -
which can hold multiple activities - and gives access to each one by its
start timestamp (used as the activity identifier, same as its <Id> in the
file).

Unlike FIT, TCX timestamps carry no time zone information at all (they're
always UTC, denoted by a trailing "Z"), and there's no per-activity field
comparable to FIT's local_timestamp/time_offset to recover the original
local time from. So TCX times parsed here stay in UTC - there is no local
time to convert to without guessing.
"""

import os
import sys
import xml.etree.ElementTree as ET

from .activities import Activities, Activity


class TcxActivities(Activities):
    """Loads every activity in a .tcx file. Public API mirrors
    FitActivity/AppleHealthActivity: list_activities, summarize_activity,
    extract_records, extract_pauses, extract_elevation (plus __iter__/
    __len__/__contains__/__getitem__, from the shared Activities base
    class). The four per-activity methods take one of the timestamps
    list_activities() returns; passing anything else raises KeyError.

    A multisport activity (triathlon, duathlon, ...) is a <MultiSportSession>
    rather than an <Activity>: one <Activity> per leg, in its <FirstSport>
    and <NextSport>s, with a <Transition> lap between them. Each of those
    legs is listed as an activity of its own; the transitions are left out.
    """

    NS = {'tcx': 'http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2'}

    # TCX "Sport" attribute values this app has a specific label for;
    # anything else (e.g. "Other") is reported as the generic "moving",
    # matching the FIT-side convention (see KNOWN_SPORTS above).
    SPORT_MAP = {'Running': 'running', 'Biking': 'cycling'}

    def __init__(self, source, name=None, callback=None):
        """Load and fully parse every activity in a .tcx file. Memory usage
        is not a concern here, unlike the previous iterparse-based version -
        the whole file is parsed up front.
        source: a path to a .tcx file, or an already-open file object (e.g.
        a zipfile.ZipExtFile).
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
        for activity_elem in self._activity_elems(tree.getroot()):
            activity_id = self._child_text(activity_elem, 'Id')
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
        records = self.extract_records(timestamp)
        total_distance_m, total_duration_s = self._totals(activity, records)
        if total_distance_m is None and total_duration_s is None and records:
            # incomplete track: the track's own totals - see stored_totals
            total_distance_m, total_duration_s = records[-1]['distance_m'], records[-1]['duration_s']
        first = self._first_trackpoint(activity)
        elevation = self.elevation_from_records(records)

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
        string), ele, heart_rate, distance_m, duration_s}, laps combined into one
        continuous track, in order. distance_m/duration_s are cumulative from
        the start (see Activities.add_cumulative_fields), from the
        trackpoints' own DistanceMeters where present, not increasing during
        pauses (see extract_pauses), ending at the laps' total
        DistanceMeters/TotalTimeSeconds - unless those cover more than the
        track does (Activities.stored_totals), in which case they aren't
        used.
        """
        activity = self._activities[timestamp]
        trackpoints = self._merged_trackpoints(activity)
        records = [
            {'lat': tp['lat'], 'lng': tp['lng'], 'time': tp['time'].isoformat(), 'ele': tp['ele'],
             'device_distance': tp['distance']}
            for tp in trackpoints
        ]
        self.add_heart_rate(records, activity['heart_rate'])
        pauses = self._pauses(trackpoints)
        return self.add_cumulative_fields(records, pauses, *self._totals(activity, records))

    def extract_pauses(self, timestamp):
        """Pause intervals for the activity starting at timestamp: a list
        of {start, end} (ISO 8601 strings). TCX has no equivalent of FIT's
        timer stop/start events, but a device stops recording trackpoints
        while paused, so they are synthesized from gaps of at least
        PAUSE_GAP_S seconds between trackpoints across which the
        trackpoints' DistanceMeters barely advanced
        (Activities.pauses_from_gaps).
        """
        activity = self._activities[timestamp]
        return self._pauses(self._merged_trackpoints(activity))

    def _pauses(self, trackpoints):
        return self.pauses_from_gaps([tp['time'] for tp in trackpoints],
                                     [tp['distance'] for tp in trackpoints])

    def _totals(self, activity, records):
        # (total_distance_m, total_duration_s) from the laps - (None, None)
        # if they cover more than the track (see stored_totals).
        return self.stored_totals(activity['start_time'], records,
                                  self._pauses(self._merged_trackpoints(activity)),
                                  *self._lap_totals(activity))

    def extract_elevation(self, timestamp):
        """{ascent, descent} in meters for the activity starting at
        timestamp, estimated by summing consecutive altitude changes across
        its records (Activities.elevation_from_records) - TCX has no
        device-reported ascent/descent summary to prefer instead, unlike
        FIT.
        """
        return self.elevation_from_records(self.extract_records(timestamp))

    # --- trackpoint helpers ----------------------------------------------

    @staticmethod
    def _lap_totals(activity):
        # (distance_m, duration_s) summed over the activity's laps - each
        # None if no lap has that value.
        laps = activity['laps']
        distances = [lap['distance_m'] for lap in laps if lap['distance_m'] is not None]
        durations = [lap['total_time_s'] for lap in laps if lap['total_time_s'] is not None]
        return (sum(distances) if distances else None, sum(durations) if durations else None)

    def _first_trackpoint(self, activity):
        trackpoints = self._merged_trackpoints(activity)
        return trackpoints[0] if trackpoints else None

    @staticmethod
    def _merged_trackpoints(activity):
        # All of an activity's laps' trackpoints combined into one track, in
        # order (laps are already chronological within the file).
        return [tp for lap in activity['laps'] for tp in lap['trackpoints']]

    # --- XML parsing (private) ------------------------------------------

    @classmethod
    def _activity_elems(cls, root):
        # Every <Activity> element in the file, in document order: those
        # directly under <Activities>, and the legs of each
        # <MultiSportSession> there.
        activities_elem = root.find('tcx:Activities', cls.NS)
        if activities_elem is None:
            return
        for elem in activities_elem:
            if elem.tag == f'{{{cls.NS["tcx"]}}}Activity':
                yield elem
            elif elem.tag == f'{{{cls.NS["tcx"]}}}MultiSportSession':
                for sport_elem in elem:
                    if sport_elem.tag in (f'{{{cls.NS["tcx"]}}}FirstSport', f'{{{cls.NS["tcx"]}}}NextSport'):
                        yield from sport_elem.findall('tcx:Activity', cls.NS)

    @classmethod
    def _sport_for(cls, sport_attr):
        return cls.SPORT_MAP.get(sport_attr, 'moving')

    @classmethod
    def _child_text(cls, elem, tag):
        child = elem.find(f'tcx:{tag}', cls.NS)
        return child.text if child is not None and child.text is not None else None

    @classmethod
    def _child_float(cls, elem, tag):
        text = cls._child_text(elem, tag)
        return float(text) if text is not None else None

    @classmethod
    def _parse_trackpoint(cls, tp_elem):
        # Returns None for a <Trackpoint> lacking a Time or Position (e.g.
        # an indoor/GPS-less sample) - such points can't be plotted anyway.
        time_text = cls._child_text(tp_elem, 'Time')
        if time_text is None:
            return None

        position = tp_elem.find('tcx:Position', cls.NS)
        if position is None:
            return None
        lat_text = cls._child_text(position, 'LatitudeDegrees')
        lng_text = cls._child_text(position, 'LongitudeDegrees')
        if lat_text is None or lng_text is None:
            return None

        return {
            'time': cls.parse_timestamp(time_text),
            'lat': float(lat_text),
            'lng': float(lng_text),
            'ele': cls._child_float(tp_elem, 'AltitudeMeters'),
            'distance': cls._child_float(tp_elem, 'DistanceMeters'),
        }

    @classmethod
    def _parse_heart_rate(cls, tp_elem):
        # (datetime, bpm) from a <Trackpoint>'s <HeartRateBpm><Value>, or
        # None if it has no time or heart rate.
        time_text = cls._child_text(tp_elem, 'Time')
        hr_elem = tp_elem.find('tcx:HeartRateBpm', cls.NS)
        value = cls._child_text(hr_elem, 'Value') if hr_elem is not None else None
        if time_text is None or value is None:
            return None
        try:
            return cls.parse_timestamp(time_text), round(float(value))
        except ValueError:
            return None

    @classmethod
    def _parse_activity(cls, activity_elem):
        # {'id': str, 'start_time': datetime, 'sport': str, 'laps': [lap, ...],
        #  'heart_rate': [(datetime, bpm), ...]},
        # where each lap is
        # {'start_time': str, 'total_time_s': float, 'distance_m': float,
        #  'trackpoints': [trackpoint, ...]}.
        laps = []
        heart_rate = []  # (datetime, bpm) from every trackpoint, with a position or not
        for lap_elem in activity_elem.findall('tcx:Lap', cls.NS):
            trackpoints = []
            for tp_elem in lap_elem.findall('tcx:Track/tcx:Trackpoint', cls.NS):
                tp = cls._parse_trackpoint(tp_elem)
                if tp is not None:
                    trackpoints.append(tp)
                sample = cls._parse_heart_rate(tp_elem)
                if sample is not None:
                    heart_rate.append(sample)

            laps.append({
                'start_time': lap_elem.get('StartTime'),
                'total_time_s': cls._child_float(lap_elem, 'TotalTimeSeconds'),
                'distance_m': cls._child_float(lap_elem, 'DistanceMeters'),
                'trackpoints': trackpoints,
            })

        # The activity starts at its <Id> (by TCX convention its start
        # time), else its first lap's StartTime, else its first trackpoint
        # - not necessarily the first trackpoint, as recording can begin
        # before the device has a GPS fix.
        activity_id = cls._child_text(activity_elem, 'Id')
        start_time = None
        for text in (activity_id, laps[0]['start_time'] if laps else None):
            try:
                start_time = cls.parse_timestamp(text)
                break
            except (TypeError, ValueError):
                pass
        if start_time is None:
            start_time = next((lap['trackpoints'][0]['time'] for lap in laps if lap['trackpoints']), None)

        return {
            'id': activity_id,
            'start_time': start_time,
            'sport': cls._sport_for(activity_elem.get('Sport')),
            'laps': laps,
            'heart_rate': heart_rate,
        }
