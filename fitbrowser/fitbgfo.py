#!python

#
#    Fit Browser
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU General Public License as published by
#    the Free Software Foundation, either version 3 of the License, or
#    (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU General Public License for more details.
#
#    You should have received a copy of the GNU General Public License
#    along with this program.  If not, see <https://www.gnu.org/licenses/>.
#

"""
Open a activity file(s) in a background, calling a callback for each
file that is processed and for all activity that is loaded.
"""

import threading

if __package__ == "fitbrowser":
    from . import fitact
else:
    import fitact

class BgFileOpener:
    """
    Open an activity file in a background, calling a callback for each
    activity that is loaded.
    """

    def __init__(self, file, activityCallback=None, fileCallback=None):
        self.file = file
        self.activities = None
        self.success = False
        self.thread = None
        self.activityCallback = activityCallback
        self.fileCallback = fileCallback
        self.canceled = False
        self.running = None
        self.thread = None

    def start(self):
        if not self.running:
            self.canceled = False
            self.running = True
            self.thread = threading.Thread(target=self.openActivities)
            self.thread.start()

    def __del__(self):
        self.close()

    def __bool__(self):
        return self.success

    @property
    def done(self):
        return not self.running

    def get(self):
        return self.activities

    def cancel(self):
        self.canceled = True

    def close(self):
        if self.thread and self.thread != threading.current_thread():
            self.thread.join()
            self.thread = None

    def wait(self):
        if self.running:
            self.close()

    def openFinished(self, success):
        self.success = success
        self.running = False
        if self.fileCallback is not None:
            self.fileCallback(self.file, True)

    def openActivities(self):
        if self.fileCallback is not None:
            self.fileCallback(self.file, False)

        try:
            self.activities = fitact.open_activities(self.file, self.activityCallback)
        except Exception as e:
            print("Oops: " + str(e))
            self.openFinished(False)
            return

        self.openFinished(not self.canceled)

class BgFilesIterator:
    """
    Iterator helper for downloading multiple files.
    """

    def __init__(self, downloader):
        self.downloader = downloader
        self.index = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self.index >= len(self.downloader):
            raise StopIteration
        this = self.downloader[self.index]
        self.index += 1
        return this

class BgFilesOpener:
    """
    Sequentially open multiple activity files in the background.
    """

    def __init__(self, files, activityCallback=None, fileCallback=None):
        self.index = 0
        self.files = files
        self.activities = None
        self.canceled = False
        self.running = False
        self.currentFile = None
        self.downloads = [None for i in range(len(files))]
        self.activityCallback = activityCallback
        self.fileCallback = fileCallback

    def start(self):
        if not self.running:
            self.index = 0
            self.activities = None
            self.canceled = False
            self.running = True
            self.downloads = [None for i in range(len(self.files))]
            self.startDownload()

    def close(self):
        if self.downloads is not None:
            for download in self.downloads:
                if download is not None:
                    download.close()

    def __bool__(self):
        success = True
        for download in self.downloads:
            if (download is None) or not bool(download):
                success = False
        return success

    def __len__(self):
        return len(self.files)

    def __iter__(self):
        return BgFilesIterator(self)

    def __contains__(self, index):
        return (index >= 0) and (index < len(self.files))

    def __getitem__(self, index):
        if index >= len(self.files):
            raise IndexError
        return self.downloads[index]

    @property
    def done(self):
        return not self.running

    def cancel(self):
        self.canceled = True
        if self.running:
            self.downloads[self.index].cancel()

    def wait(self):
        while self.running:
            if self.index >= len(self.files):
                return
            self.downloads[self.index].wait()

    def startDownload(self):
        if (self.index < len(self.files)) and not self.canceled:
            file = self.files[self.index]
            self.downloads[self.index] = BgFileOpener(file, self.activityCallback, self.openFinished)
            self.downloads[self.index].start()
        elif self.running:
            if bool(self):
                self.activities = fitact.MergedActivities([sub.activities for sub in self.downloads])
            self.running = False

    def openFinished(self, currentFile, isFinished):
        if self.fileCallback is not None:
            self.fileCallback(currentFile, isFinished)
        if not isFinished:
            self.currentFile = currentFile
            return
        if not self.running or self.canceled:
            return
        if self.downloads[self.index] is None:
            return
        if self.downloads[self.index].done:
            self.downloads[self.index].close()
            self.index += 1
            self.startDownload()

    def getCurrentName(self):
        return self.currentFile

class BgLocationResolver:
    """
    For each location group, look up its location using the geonames
    server. Call a callback for each location.
    The geoLocator may be slow, since it does a network request.
    When done, all locations are in the geoLocator's cache.
    """

    def __init__(self, locationGroups, geoLocator, locationCallback=None):
        self.locationGroups = locationGroups
        self.geoLocator = geoLocator
        self.locationCallback = locationCallback
        self.success = False
        self.running = False
        self.canceled = False
        self.thread = None

    def start(self):
        if not self.running:
            self.success = False
            self.running = True
            self.canceled = False
            self.thread = None
            self.thread = threading.Thread(target=self.resolveLocations)
            self.thread.start()

    def __del__(self):
        self.close()

    def __bool__(self):
        return self.success

    @property
    def done(self):
        return not self.running

    def cancel(self):
        self.canceled = True

    def close(self):
        if self.thread and self.thread != threading.current_thread():
            self.thread.join()
            self.thread = None

    def wait(self):
        if self.running:
            self.close()

    def resolveFinished(self, success):
        self.success = success
        self.running = False

    def resolveLocations(self):
        # pylint: disable=duplicate-code
        for locationGroup in self.locationGroups:
            try:
                if self.geoLocator is not None:
                    place = self.geoLocator.nearest_city(locationGroup.lat, locationGroup.lng)
                else:
                    place = None
            except:
                place = None

            if place is not None:
                location = f"{str(place[1])}, {str(place[0])}"
            else:
                location = f"{locationGroup.lat:.5f},{locationGroup.lng:.5f}"

            if self.locationCallback is not None:
                self.locationCallback(location)

        self.resolveFinished(not self.canceled)
