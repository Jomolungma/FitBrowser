"""Views onto another Activities instance:

- ActivitiesSubset: the base class - some of another instance's
  activities, given by their start timestamps.
- ActivitiesFilteredByLocation: only the activities that start within a
  given distance of a given point.
- ActivitiesFilteredByDate: only the activities that start between two
  dates/times.
- ActivitiesFilteredWithLocationOnly: only the activities with a start
  location.
- ActivitiesFilteredBySport: only the activities of one sport.
- FilteredActivities: the activities matching a set of filter properties.
- LocationGroup: the activities of one group of nearby start locations.
- ActivitiesGroupedByLocation: sorts the activities into groups of nearby
  start locations (LocationGroup).
"""

import math

if __package__ == "fitbrowser.fitact":
    from ..fitutils import haversine_m
else:
    from fitutils import haversine_m

from .activities import Activities


class ActivitiesSubset(Activities):
    """A view onto some of another Activities instance's activities, given
    by their start timestamps. Public API mirrors the other classes:
    list_activities, summarize_activity, extract_records, extract_pauses,
    extract_elevation (plus __iter__/__len__/__contains__/__getitem__, from
    the shared Activities base class). The four per-activity methods take
    one of the timestamps list_activities() returns; passing anything else
    raises KeyError. Base class for ActivitiesFilteredByLocation and
    LocationGroup.
    """

    def __init__(self, activities, timestamps):
        """activities: the Activities instance to take a subset of. Nothing
        is copied, this just indexes into it.
        timestamps: the start timestamps of the activities to include, in
        chronological order.
        """
        self.activities = activities
        self._timestamp_set = set(timestamps)
        super().__init__(timestamps)

    # --- per-activity access, given a timestamp -----------------------

    def summarize_activity(self, timestamp):
        self._check_timestamp(timestamp)
        return self.activities.summarize_activity(timestamp)

    def extract_records(self, timestamp):
        self._check_timestamp(timestamp)
        return self.activities.extract_records(timestamp)

    def extract_pauses(self, timestamp):
        self._check_timestamp(timestamp)
        return self.activities.extract_pauses(timestamp)

    def extract_elevation(self, timestamp):
        self._check_timestamp(timestamp)
        return self.activities.extract_elevation(timestamp)

    def _check_timestamp(self, timestamp):
        # The underlying instance would happily serve activities outside
        # this subset, so reject those here.
        if timestamp not in self._timestamp_set:
            raise KeyError(timestamp)


class ActivitiesFilteredByLocation(ActivitiesSubset):
    """A view onto another Activities instance, restricted to the activities
    whose start location lies within a given distance of a given point.
    Same public API as ActivitiesSubset.

    Activities with no known start location (e.g. GPS-less ones) are
    excluded, since they can't be placed relative to the given point.
    """

    def __init__(self, activities, lat, lng, distance_km):
        """activities: the Activities instance to filter. Nothing is copied,
        this just indexes into it.
        lat, lng: the center point, in degrees.
        distance_km: maximum great-circle distance, in kilometers, between
        the center point and an activity's start location for that activity
        to be included.
        """
        self.lat = lat
        self.lng = lng
        self.distance_km = distance_km

        max_distance_m = distance_km * 1000
        timestamps = []
        for timestamp in activities.list_activities():
            location = self.start_location(activities, timestamp)
            if location is None:
                continue
            if haversine_m(lat, lng, *location) <= max_distance_m:
                timestamps.append(timestamp)

        # activities.list_activities() is already in chronological order.
        super().__init__(activities, timestamps)


class ActivitiesFilteredByDate(ActivitiesSubset):
    """A view onto another Activities instance, restricted to the activities
    starting between two points in time, both inclusive. Same public API as
    ActivitiesSubset.

    Each bound can be a date or a datetime (or None, for no bound on that
    side). A date covers that whole calendar day, so from_time=to_time=
    date(2026, 1, 1) selects every activity starting on January 1st. Dates
    are compared against each activity's local start date. A naive datetime
    is likewise compared against an activity's local wall-clock start time,
    whereas a timezone-aware one is compared as an exact instant.
    """

    def __init__(self, activities, from_time, to_time):
        """activities: the Activities instance to filter. Nothing is copied,
        this just indexes into it.
        from_time, to_time: the earliest/latest start time to include - a
        date, a datetime, or None (unbounded).
        """
        self.from_time = from_time
        self.to_time = to_time

        timestamps = [
            timestamp for timestamp in activities.list_activities()
            if (from_time is None or self.compare_timestamp(timestamp, from_time) >= 0)
            and (to_time is None or self.compare_timestamp(timestamp, to_time) <= 0)
        ]

        # activities.list_activities() is already in chronological order.
        super().__init__(activities, timestamps)


class ActivitiesFilteredWithLocationOnly(ActivitiesSubset):
    """A view onto another Activities instance, restricted to the activities
    that have a GPS location.
    """

    def __init__(self, activities):
        """activities: the Activities instance to filter. Nothing is copied,
        this just indexes into it.
        """

        timestamps = []
        for timestamp in activities.list_activities():
            location = self.start_location(activities, timestamp)
            if location is None:
                continue
            timestamps.append(timestamp)

        # activities.list_activities() is already in chronological order.
        super().__init__(activities, timestamps)


class ActivitiesFilteredBySport(ActivitiesSubset):
    """A view onto another Activities instance, restricted to the activities
    that have the chosen sport.
    """

    def __init__(self, activities, sport):
        """activities: the Activities instance to filter. Nothing is copied,
        this just indexes into it.
        sport: the name of the sport to select.
        """

        timestamps = []
        self.sport = sport.casefold()

        for activity in activities:
            summary = activity.summary()
            if summary["sport"].casefold() == self.sport:
                timestamps.append(activity.time())

        # activities.list_activities() is already in chronological order.
        super().__init__(activities, timestamps)


class FilteredActivities(ActivitiesSubset):
    """A view onto another Activities instance, restricted to the activities
    that have the chosen properties.
    """

    defaultLocationRadius_m = 10000

    def __init__(self, activities, props):
        self.sport = props["sport"].casefold() if "sport" in props and props["sport"] is not None else None

        self.fromDate = props["fromDate"] if "fromDate" in props else None
        self.toDate = props["toDate"] if "toDate" in props else None

        self.fromDist_m = props["fromDist_m"] if "fromDist_m" in props and props["fromDist_m"] is not None else None
        self.toDist_m = props["toDist_m"] if "toDist_m" in props and props["toDist_m"] is not None else None

        self.withLocationOnly = props["withLocationOnly"] if "withLocationOnly" in props else None
        self.location = props["location"] if "location" in props else None
        self.radius_m = props["radius_m"] if "radius_m" in props and props["radius_m"] is not None else FilteredActivities.defaultLocationRadius_m

        timestamps = []
        for activity in activities:
            summary = activity.summary()

            if self.sport is not None and summary["sport"].casefold() != self.sport:
                continue

            if self.fromDate is not None and self.compare_timestamp(activity.time(), self.fromDate) < 0:
                continue
            if self.toDate is not None and self.compare_timestamp(activity.time(), self.toDate) > 0:
                continue

            if self.fromDist_m is not None and summary["distance_m"] < self.fromDist_m:
                continue
            if self.toDist_m is not None and summary["distance_m"] > self.toDist_m:
                continue

            if self.withLocationOnly is not None and self.withLocationOnly:
                if summary["start_lat"] is None or summary["start_lng"] is None:
                    continue

            if self.location is not None:
                if summary["start_lat"] is None or summary["start_lng"] is None:
                    continue
                if haversine_m(summary["start_lat"], summary["start_lng"],
                                    self.location[0], self.location[1]) > self.radius_m:
                    continue

            timestamps.append(activity.time())

        super().__init__(activities, timestamps)

    @property
    def filterProperties(self):
        props = dict()

        if self.sport is not None:
            props["sport"] = self.sport

        if self.fromDate is not None:
            props["fromDate"] = self.fromDate
        if self.toDate is not None:
            props["toDate"] = self.toDate

        if self.fromDist_m is not None:
            props["fromDist_m"] = self.fromDist_m
        if self.toDist_m is not None:
            props["toDist_m"] = self.toDist_m

        if self.withLocationOnly is not None:
            props["withLocationOnly"] = self.withLocationOnly

        if self.location is not None:
            props["location"] = self.location
            props["radius_m"] = self.radius_m

        return props

class LocationGroup(ActivitiesSubset):
    """One group of an ActivitiesGroupedByLocation: the activities assigned
    to it, plus its center (lat, lng, in degrees) - the start location of
    the group's first activity. Same public API as ActivitiesSubset.
    """

    def __init__(self, activities, lat, lng, timestamps):
        self.lat = lat
        self.lng = lng
        super().__init__(activities, timestamps)

    def describe(self):
        """Summary of this group, e.g. for a map marker: {lat, lng} (the
        mean start location of its activities - not its center, which is
        just its first activity's start location), count, first/last
        (dates of its first/last activity, ISO 8601 strings), and sports
        (sport -> number of activities, most frequent first).
        """
        summaries = [activity.summary() for activity in self]

        # Mean of the unit vectors rather than of raw lat/lng, so a group
        # straddling the antimeridian doesn't average out to the wrong side
        # of the globe.
        x = y = z = 0.0
        for s in summaries:
            lat, lng = math.radians(s['start_lat']), math.radians(s['start_lng'])
            x += math.cos(lat) * math.cos(lng)
            y += math.cos(lat) * math.sin(lng)
            z += math.sin(lat)
        lat = math.degrees(math.atan2(z, math.hypot(x, y)))
        lng = math.degrees(math.atan2(y, x))

        # A group's activities are already in chronological order.
        times = self.list_activities()
        sports = {}
        for s in summaries:
            sports[s['sport']] = sports.get(s['sport'], 0) + 1

        return {
            'lat': lat,
            'lng': lng,
            'count': len(self),
            'first': times[0].date().isoformat(),
            'last': times[-1].date().isoformat(),
            'sports': dict(sorted(sports.items(), key=lambda kv: -kv[1])),
        }


class ActivitiesGroupedByLocation:
    """Groups another Activities instance's activities by start location.
    Activities are visited in chronological order; each joins the existing
    group whose center is nearest to its start location, provided that's
    within the given distance - otherwise it starts a new group, centered on
    its own start location. A group's center never moves once created.

    The groups are available as `groups`, a list of LocationGroup in order
    of creation (i.e. by their first activity's start time), and this
    object can also be iterated/indexed/len()'d directly as that list.

    Activities with no known start location (e.g. GPS-less ones) aren't
    assigned to any group.
    """

    def __init__(self, activities, distance_km):
        """activities: the Activities instance to group. Nothing is copied,
        the groups just index into it.
        distance_km: maximum great-circle distance, in kilometers, between
        a group's center and an activity's start location for that activity
        to join the group.
        """
        self.activities = activities
        self.distance_km = distance_km

        max_distance_m = distance_km * 1000
        groups = []  # [lat, lng, [timestamp, ...]] per group, in creation order
        for timestamp in activities.list_activities():
            location = ActivitiesSubset.start_location(activities, timestamp)
            if location is None:
                continue

            nearest, nearest_distance_m = None, None
            for group in groups:
                distance_m = haversine_m(group[0], group[1], *location)
                if distance_m <= max_distance_m and (nearest is None or distance_m < nearest_distance_m):
                    nearest, nearest_distance_m = group, distance_m

            if nearest is not None:
                nearest[2].append(timestamp)
            else:
                groups.append([location[0], location[1], [timestamp]])

        # Timestamps were visited in chronological order, so each group's
        # list already is too.
        self.groups = [LocationGroup(activities, lat, lng, timestamps) for lat, lng, timestamps in groups]

    def __iter__(self):
        return iter(self.groups)

    def __len__(self):
        return len(self.groups)

    def __getitem__(self, index):
        return self.groups[index]

    def find_by_location(self, lat, lng):
        """The LocationGroup whose center lies within self.distance_km
        (great-circle distance) of lat/lng (degrees) - the nearest one if
        several do, i.e. the group an activity starting there would join.
        None if no group is within range.
        """
        max_distance_m = self.distance_km * 1000
        nearest, nearest_distance_m = None, None
        for group in self.groups:
            distance_m = haversine_m(group.lat, group.lng, lat, lng)
            if distance_m <= max_distance_m and (nearest is None or distance_m < nearest_distance_m):
                nearest, nearest_distance_m = group, distance_m
        return nearest
