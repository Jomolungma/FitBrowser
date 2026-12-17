"""Helpers for FitBrowser that are not specific to activities:

- haversine_m(): great-circle distance between two lat/lng points.
- Calendar: the years/months/days that have at least one entry, with
  navigation to the previous/next one.
- LocationSet: a set of lat/lng locations that leaves out any location
  within a given distance of one already in it.
"""

import math
from datetime import date

EARTH_RADIUS_M = 6371008.8  # mean Earth radius, for haversine distances


def haversine_m(lat1, lng1, lat2, lng2):
    """Great-circle (haversine) distance in meters between two points
    given in degrees.
    """
    lat1, lng1 = math.radians(lat1), math.radians(lng1)
    lat2, lng2 = math.radians(lat2), math.radians(lng2)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


class Calendar:
    """
    Helper class for a calendar, with navigation.

    This calendar collects all dates for which messages are available.
    I.e., it is not a general-purpose wall calendar, but it only has
    entries for which at least one message is available.

    E.g., "getNextDay" returns the next day for which there is a
    chat message. If there are messages on Jan 17 and Feb 12,
    getNextDay(Jan 17) would not return Jan 18, but Feb 12.
    """

    def __init__(self):
        # A sorted array of years.
        self.years = list()
        # For each year, a sorted array of months.
        self.months = dict()
        # For each year and each month, a sorted array of days.
        self.days = dict()

    def __contains__(self, timestamp):
        year, month, day = timestamp.year, timestamp.month, timestamp.day
        return (year in self.days) and (month in self.days[year]) and (day in self.days[year][month])

    def add(self, timestamp):
        year, month, day = timestamp.year, timestamp.month, timestamp.day

        if year not in self.years:
            self.years.append(year)
            self.years.sort()
            self.months[year] = list()
            self.days[year] = dict()

        if month not in self.months[year]:
            self.months[year].append(month)
            self.months[year].sort()
            self.days[year][month] = list()

        if day not in self.days[year][month]:
            self.days[year][month].append(day)
            self.days[year][month].sort()

    #
    # Get the first and last days.
    #

    @property
    def first(self):
        year, month, day = self.getFirstDay()
        return date(year, month, day)

    @property
    def last(self):
        year, month, day = self.getLastDay()
        return date(year, month, day)

    #
    # Get the first and last years, months and days.
    #

    def getFirstYear(self):
        return self.years[0] if len(self.years) > 0 else None

    def getLastYear(self):
        return self.years[-1] if len(self.years) > 0 else None

    def getFirstMonth(self, year=None):
        firstYear = year if year else self.getFirstYear()
        return firstYear, self.months[firstYear][0] if firstYear else None

    def getLastMonth(self, year=None):
        lastYear = year if year else self.getLastYear()
        return lastYear, self.months[lastYear][-1] if lastYear else None

    def getFirstDay(self, year=None, month=None):
        firstYear = year if year else self.getFirstYear()
        firstMonth = month if month else self.getFirstMonth(firstYear)[1]
        return firstYear, firstMonth, self.days[firstYear][firstMonth][0] if firstYear else None

    def getLastDay(self, year=None, month=None):
        lastYear = year if year else self.getLastYear()
        lastMonth = month if month else self.getLastMonth(lastYear)[1]
        return lastYear, lastMonth, self.days[lastYear][lastMonth][-1] if lastYear else None

    #
    # Find the previous available year.
    #

    def getPrevYear(self, year):
        yp = self.years.index(year)
        if yp > 0:
            prevYear = self.years[yp-1]
            return prevYear
        return None

    #
    # Find the previous available month.
    #

    def getPrevMonth(self, year, month):
        mp = self.months[year].index(month)
        if mp > 0:
            prevMonth = self.months[year][mp-1]
            return year, prevMonth
        prevYear = self.getPrevYear(year)
        if prevYear:
            prevMonth = self.months[prevYear][-1]
            return prevYear, prevMonth
        return None, None

    #
    # Find the previous available day.
    #

    def getPrevDay(self, year, month, day):
        dp = self.days[year][month].index(day)
        if dp > 0:
            prevDay = self.days[year][month][dp-1]
            return year, month, prevDay
        prevYear, prevMonth = self.getPrevMonth(year, month)
        if prevMonth:
            prevDay = self.days[prevYear][prevMonth][-1]
            return prevYear, prevMonth, prevDay
        return None, None, None

    #
    # Find the next available year.
    #

    def getNextYear(self, year):
        yp = self.years.index(year)
        if (yp+1) < len(self.years):
            nextYear = self.years[yp+1]
            return nextYear
        return None

    #
    # Find the next available month.
    #

    def getNextMonth(self, year, month):
        mp = self.months[year].index(month)
        if (mp+1) < len(self.months[year]):
            nextMonth = self.months[year][mp+1]
            return year, nextMonth
        nextYear = self.getNextYear(year)
        if nextYear:
            nextMonth = self.months[nextYear][0]
            return nextYear, nextMonth
        return None, None

    #
    # Find the next available day.
    #

    def getNextDay(self, year, month, day):
        dp = self.days[year][month].index(day)
        if (dp+1) < len(self.days[year][month]):
            nextDay = self.days[year][month][dp+1]
            return year, month, nextDay
        nextYear, nextMonth = self.getNextMonth(year, month)
        if nextMonth:
            nextDay = self.days[nextYear][nextMonth][0]
            return nextYear, nextMonth, nextDay
        return None, None, None


class LocationSet:
    """A set of locations (lat, lng in degrees) in which nearby locations
    count as the same: add() only adds a location if no location already in
    the set lies within distance_km (great-circle distance) of it.
    Iterating yields the (lat, lng) tuples in the order they were added;
    len() and `in` work as for a set ((lat, lng) in s is True if a location
    in the set lies within distance_km of it).

    Locations are filed in bands of latitude distance_km wide, so add() and
    `in` only compare against the locations in three bands rather than the
    whole set: two points further apart in latitude than distance_km are
    always further apart than that.
    """

    def __init__(self, distance_km):
        """distance_km: a location within this many kilometers of one
        already in the set is not added again. 0 means only exact duplicates
        are left out.
        """
        self.distance_km = distance_km
        self._max_distance_m = distance_km * 1000
        # Width of a latitude band in degrees (None: one band per latitude).
        self._band_deg = math.degrees(self._max_distance_m / EARTH_RADIUS_M) if distance_km > 0 else None
        self._locations = []  # (lat, lng), in order added
        self._bands = {}  # band index -> [(lat, lng), ...]

    def _band(self, lat):
        return lat if self._band_deg is None else math.floor(lat / self._band_deg)

    def _nearby(self, lat, lng):
        # The location in the set within distance_km of lat/lng, or None.
        band = self._band(lat)
        neighbors = (band,) if self._band_deg is None else (band - 1, band, band + 1)
        for neighbor in neighbors:
            for location in self._bands.get(neighbor, ()):
                if haversine_m(location[0], location[1], lat, lng) <= self._max_distance_m:
                    return location
        return None

    def add(self, lat, lng):
        """Add the location lat/lng (degrees) unless one within distance_km
        of it is already in the set. Returns True if it was added, False if
        not.
        """
        if self._nearby(lat, lng) is not None:
            return False
        location = (lat, lng)
        self._locations.append(location)
        self._bands.setdefault(self._band(lat), []).append(location)
        return True

    def find(self, lat, lng):
        """The (lat, lng) in the set that lat/lng counts as a duplicate of,
        i.e. one within distance_km of it - or None if there is none.
        """
        return self._nearby(lat, lng)

    def __contains__(self, location):
        return self._nearby(*location) is not None

    def __iter__(self):
        return iter(self._locations)

    def __len__(self):
        return len(self._locations)
