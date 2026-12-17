"""ZippedActivities: loads every .fit/.tcx/.gpx/.logbook3 file in a Zip
archive - streamed from memory, nothing extracted to disk - using the
matching class for each entry, merged into one timeline.
"""

import os
import sys
import zipfile

from .activities import MergedActivities
from .fitactivity import FitActivity
from .tcxactivities import TcxActivities
from .logbook3activities import Logbook3Activities
from .applehealthactivity import AppleHealthActivity


# The formats ZippedActivities loads from inside an archive - every class
# here takes (stream, name=...) - i.e. everything but a nested .zip.
ZIPPED_EXTENSIONS = {
    '.fit': FitActivity,
    '.tcx': TcxActivities,
    '.logbook3': Logbook3Activities,
    '.gpx': AppleHealthActivity,
}


class ZippedActivities(MergedActivities):
    """Loads every activity file in a Zip archive - any entry, in any
    subdirectory, whose extension is one of ZIPPED_EXTENSIONS (.fit, .tcx,
    .gpx, .logbook3) - and merges them all into one timeline, exactly like
    MergedActivities does for separate files. An Apple Health export XML in
    the archive provides the heart rate of its .gpx routes (see
    AppleHealthActivity.read_heart_rate); other entries are ignored.

    Nothing is extracted to disk: each entry is opened as an in-memory
    stream (zipfile.ZipFile.open()) and handed straight to the class for its
    extension, which parses it from that stream. An entry that fails to
    parse is skipped with a warning on stderr rather than aborting the
    whole archive.
    """

    def __init__(self, zip_path, callback=None):
        """Load and parse every activity file in a Zip archive. Memory usage
        is not a concern - the whole archive is parsed up front.
        callback: if not None, passed on to each entry's class, which calls
        it with each Activity as it has been loaded.
        """
        self.zip_path = zip_path
        activities_list = []

        with zipfile.ZipFile(zip_path) as archive:
            entries = sorted((info for info in archive.infolist() if not info.is_dir()),
                             key=lambda i: i.filename)
            heart_rate = self._read_apple_heart_rate(archive, entries)
            for info in entries:
                ext = os.path.splitext(info.filename)[1].lower()
                activity_class = ZIPPED_EXTENSIONS.get(ext)
                if activity_class is None:
                    continue
                kwargs = {'heart_rate': heart_rate} if activity_class is AppleHealthActivity else {}
                try:
                    with archive.open(info) as stream:
                        activities = activity_class(stream, name=info.filename, callback=callback, **kwargs)
                except Exception as err:
                    print(f'warning: skipping {info.filename}: {err}', file=sys.stderr)
                    continue
                if len(activities) == 0:
                    print(f'warning: {info.filename} has no activities with a determinable start time, excluding it', file=sys.stderr)
                    continue
                activities_list.append(activities)

        super().__init__(activities_list)

    @staticmethod
    def _read_apple_heart_rate(archive, entries):
        # The heart rate readings of the first Apple Health export XML in
        # the archive (see AppleHealthActivity.read_heart_rate), for its
        # .gpx routes - None if there is none.
        for info in entries:
            if not info.filename.lower().endswith('.xml'):
                continue
            with archive.open(info) as stream:
                heart_rate = AppleHealthActivity.read_heart_rate(stream)
            if heart_rate is not None:
                return heart_rate
        return None
