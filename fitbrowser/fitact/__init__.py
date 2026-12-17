"""Reading activity files - Garmin FIT/TCX, SportTracks logbook3, Apple
Health GPX - in one place. The package is split into these modules:

- activities: the Activities base class all the classes below derive
  from, plus Activity (one activity in an Activities container),
  ActivityIterator, and MergedActivities, which combines several
  Activities instances into one timeline.
- fitactivity: FitActivity, for a single .FIT file - one activity, or one
  per leg of a multisport activity.
- tcxactivities: TcxActivities, for a Garmin Training Center Database
  (.tcx) file, which can hold multiple activities.
- logbook3activities: Logbook3Activities, for a SportTracks 3 logbook
  (.logbook3) file.
- applehealthactivity: AppleHealthActivity, for a single workout route
  .gpx file from an Apple Health export.
- zippedactivities: ZippedActivities, for every .fit/.tcx/.gpx/.logbook3
  file in a Zip archive, merged into one timeline.
- filter: views that keep some of another instance's activities (by
  location, date, sport, ...), or group them by start location.

This module itself holds open_activities and the helpers it needs:

- open_activities(path): picks whichever of the classes above matches
  path's extension (.fit / .zip / .tcx / .logbook3 / .gpx) - or, for an
  open stream (io.BytesIO, io.StringIO, ...), the stream's content.

It also re-exports the classes of the modules above, so that e.g.
fitact.FitActivity works without naming the module.

All of these classes have the identical public API: list_activities,
summarize_activity, extract_records, extract_pauses, extract_elevation -
plus __iter__/__len__/__contains__/__getitem__, inherited from the shared
Activities base class - which is what lets every supported file type be
treated uniformly instead of needing separate tools per format.
"""

import io
import os
import xml.etree.ElementTree as ET

from .activities import Activity, ActivityIterator, Activities, MergedActivities, KNOWN_SPORTS
from .fitactivity import FitActivity
from .tcxactivities import TcxActivities
from .logbook3activities import Logbook3Activities
from .applehealthactivity import AppleHealthActivity
from .zippedactivities import ZippedActivities, ZIPPED_EXTENSIONS
from .filter import (ActivitiesSubset, ActivitiesFilteredByLocation, ActivitiesFilteredByDate,
                     ActivitiesFilteredWithLocationOnly, ActivitiesFilteredBySport,
                     FilteredActivities, LocationGroup, ActivitiesGroupedByLocation)


EXTENSIONS = {
    '.fit': FitActivity,
    '.zip': ZippedActivities,
    '.tcx': TcxActivities,
    '.logbook3': Logbook3Activities,
    '.gpx': AppleHealthActivity,
}


# XML root element namespaces, by the class that loads such a document.
XML_NAMESPACES = {
    TcxActivities.NS['tcx']: TcxActivities,
    Logbook3Activities.NS['st']: Logbook3Activities,
    AppleHealthActivity.NS['gpx']: AppleHealthActivity,
}

# Byte order marks an XML document may start with.
XML_BOMS = (b'\xef\xbb\xbf', b'\xff\xfe', b'\xfe\xff')


def _rewindable(stream):
    """stream itself if it can seek, otherwise an in-memory copy of the
    rest of it (io.BytesIO or io.StringIO), so that it can be peeked into
    and then handed on from where it started.
    """
    try:
        if stream.seekable():
            return stream
    except (AttributeError, ValueError):
        pass
    data = stream.read()
    return io.StringIO(data) if isinstance(data, str) else io.BytesIO(data)


def _xml_root_class(stream):
    """The class (see XML_NAMESPACES) that loads the XML document in stream,
    judging by its root element's namespace - None if it is none of them,
    or not XML at all. Only reads up to the root element's start tag; the
    caller rewinds stream afterwards.
    """
    try:
        _, root = next(ET.iterparse(stream, events=('start',)))
    except (ET.ParseError, StopIteration):
        return None
    namespace = root.tag[1:].split('}', 1)[0] if root.tag.startswith('{') else ''
    return XML_NAMESPACES.get(namespace)


def _stream_class(stream):
    """The Activities class that loads the data in stream, an open binary
    (or, for XML only, text) stream positioned at the start of the data:
    - FIT: a 12- or 14-byte header with ".FIT" at offset 8;
    - ZIP: starting with the "PK\\x03\\x04" (or, if empty, "PK\\x05\\x06")
      signature;
    - XML (optionally after a byte order mark and whitespace): TCX,
      Logbook3 or GPX, depending on the root element's namespace.
    Leaves stream at the position it started at. Raises ValueError if the
    data is none of these.
    """
    start = stream.tell()
    try:
        head = stream.read(16)
        if isinstance(head, str):
            is_xml = head.lstrip('﻿ \t\r\n').startswith('<')
        elif len(head) >= 12 and head[0] in (12, 14) and head[8:12] == b'.FIT':
            return FitActivity
        elif head[:4] in (b'PK\x03\x04', b'PK\x05\x06'):
            return ZippedActivities
        else:
            is_xml = head.startswith(XML_BOMS) or head.lstrip(b' \t\r\n').startswith(b'<')
        if is_xml:
            stream.seek(start)
            activity_class = _xml_root_class(stream)
            if activity_class is not None:
                return activity_class
            raise ValueError(f'Unsupported XML document in {getattr(stream, "name", "stream")} '
                             '(expected TCX, Logbook3 or GPX)')
        raise ValueError(f'Unsupported data in {getattr(stream, "name", "stream")} '
                         '(expected FIT, ZIP, TCX, Logbook3 or GPX)')
    finally:
        stream.seek(start)


def open_activities(path, callback=None):
    """Return an instance of whichever Activities class matches path's
    extension (see EXTENSIONS: .fit / .zip / .tcx / .logbook3 / .gpx) - or, if
    path is a list of two or more paths, a MergedActivities combining all
    of their activities into a single timeline. A list of exactly one path
    is treated the same as passing that path directly.
    path may also be an open stream (e.g. io.BytesIO, io.StringIO or a
    file object), or a list may contain streams: then the format is told
    from the data itself instead (see _stream_class) - FIT, ZIP, or XML
    with a TCX, Logbook3 or GPX root element. A text stream can only hold
    XML. A stream that cannot seek is read into memory first.
    callback: if not None, called with each Activity (wrapping the
    per-file container it was loaded into) as soon as it has been loaded -
    e.g. to report progress while a large file or archive loads. With
    several paths, an activity duplicated across files is reported for
    each file, though the merged timeline keeps only the first.
    Raises ValueError for an unrecognized extension or stream content.
    """
    if isinstance(path, (list, tuple)):
        if len(path) == 1:
            return open_activities(path[0], callback)
        return MergedActivities([open_activities(p, callback) for p in path])

    if not isinstance(path, (str, os.PathLike)):
        stream = _rewindable(path)
        activity_class = _stream_class(stream)
        name = getattr(path, 'name', None)
        if activity_class is ZippedActivities:
            return activity_class(stream, callback=callback)
        return activity_class(stream, name=name, callback=callback)

    ext = os.path.splitext(path)[1].lower()
    activity_class = EXTENSIONS.get(ext)
    if activity_class is None:
        expected = ', '.join(sorted(EXTENSIONS))
        raise ValueError(f'Unsupported file type "{ext}" for {path} (expected one of: {expected})')
    return activity_class(path, callback=callback)
