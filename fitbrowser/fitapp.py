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
The classes here integrate the handling of activity files, HTML formatting
and HTTP serving -- everything except the user interface.
"""

import time
import webbrowser

if __package__ == "fitbrowser":
    from . import fitact
    from . import fitbgfo
    from . import fithttp
    from . import fitconfig
    from . import fitgeo
    from . import fithtml
else:
    import fitact
    import fitbgfo
    import fithttp
    import fitconfig
    import fitgeo
    import fithtml

class Model:
    """
    This class encapsulates all activity data, i.e., it is the model in MVC terms.
    """

    def __init__(self, useConfigFile=True, configFile=None):
        self.unfilteredActivities = None
        self.filteredActivities = None
        self.groupedActivities = None
        self.config = fitconfig.FitConfig(useConfigFile, configFile)

    @property
    def is_filtered(self):
        return self.filteredActivities is not None

    def reset(self):
        self.activities = None

    @property
    def activities(self):
        return self.filteredActivities if self.is_filtered else self.unfilteredActivities

    @activities.setter
    def activities(self, value):
        self.filteredActivities = None

        if value is not None and self.config["withLocationOnly"] is True:
            self.unfilteredActivities = fitact.ActivitiesFilteredWithLocationOnly(value)
        else:
            self.unfilteredActivities = value

        if value is not None:
            self.groupedActivities = fitact.ActivitiesGroupedByLocation(self.activities, self.config["groupRadiusKm"])
        else:
            self.groupedActivities = None

    @property
    def geoLocator(self):
        return fitgeo.NearestCity(self.config)

    @property
    def filter(self):
        if isinstance(self.filteredActivities, fitact.FilteredActivities):
            return self.filteredActivities.filterProperties
        else:
            return None

    @filter.setter
    def filter(self, filterProperties):
        if self.activities is None:
            return
        if filterProperties is None:
            self.filteredActivities = None
        else:
            if isinstance(self.activities, fitact.FilteredActivities):
                self.filteredActivities = None
            self.filteredActivities = fitact.FilteredActivities(self.activities, filterProperties)
        self.groupedActivities = fitact.ActivitiesGroupedByLocation(self.activities, self.config["groupRadiusKm"])

    def applyWithLocationOnly(self):
        if self.activities is None:
            return
        if isinstance(self.activities, fitact.ActivitiesFilteredWithLocationOnly):
            return
        self.filteredActivities = fitact.ActivitiesFilteredWithLocationOnly(self.activities)
        self.groupedActivities = fitact.ActivitiesGroupedByLocation(self.activities, self.config["groupRadiusKm"])

class App:
    """
    This class does everything but the UI.
    """

    def __init__(self, useConfigFile=True, configFile=None):
        self.model = Model(useConfigFile, configFile)
        self.running = False
        self.httpHtmlGlue = None
        self.httpServerManager = None
        self.httpBackend = None
        self.statisticsCollector = None
        self.resourceGenerator = None

    def __del__(self):
        self.stop()

    @property
    def url(self):
        return self.httpServerManager.url

    def setStatisticsCollector(self, collector):
        self.statisticsCollector = collector

    def configure(self, configData):
        self.model.config.load()
        self.model.config.merge(configData)

    def updateConfiguration(self):
        self.model.config.save()

    def open(self, files):
        activities = fitact.open_activities(files)
        self.setActivities(activities)

    def setActivities(self, activities):
        self.stop()
        self.model.activities = activities

    def close(self):
        self.stop()
        self.model.reset()

    def startHttpServer(self):
        if self.httpServerManager:
            return
        self.resourceGenerator = fithtml.ResourceGenerator(self.model)
        self.httpBackend = fithttp.HttpHtmlGlue(self.resourceGenerator)
        if self.statisticsCollector:
            self.httpBackend.setStatisticsCollector(self.statisticsCollector)
        self.httpServerManager = fithttp.FitHttpServerManager(self.httpBackend)
        self.httpServerManager.configure(self.model.config["http"])
        self.httpServerManager.start()

    def start(self):
        if self.model.activities is None:
            return
        self.running = True
        self.startHttpServer()

    def stop(self):
        if self.httpServerManager:
            self.httpServerManager.stop()
            self.httpServerManager = None
        self.running = False
        self.updateConfiguration()

class ConsoleFileOpener(fitbgfo.BgFilesOpener):
    """
    Halper class to open activity files in the background, showing progress
    on the console.
    """

    updatePeriodMs = 200

    def __init__(self, files, verbosity):
        self.verbosity = verbosity
        self.fileCount = 0
        self.totalCount = 0
        self.lastActivity = None
        self.currentFile = None
        super().__init__(files, self.activityLoaded, self.fileLoaded)

    def run(self):
        self.currentFile = None
        self.lastActivity = time.time()
        self.start()
        self.wait()
        self.finish()
        return self.activities

    def fileLoaded(self, fileName, isFinished):
        self.currentFile = fileName
        if self.verbosity > 0:
            if not isFinished:
                self.fileCount = 0
                print(f"Loading \"{self.currentFile}\" ... {self.fileCount} ", end="\r", flush=True)
            else:
                self.totalCount += self.fileCount
                print(f"Loading \"{self.currentFile}\" ... {self.fileCount} done.")

    def activityLoaded(self, activity):
        self.fileCount += 1
        if self.verbosity > 1:
            now = time.time()
            if ((now - self.lastActivity) * 1000) >= ConsoleFileOpener.updatePeriodMs:
                print(f"Loading \"{self.currentFile}\" ... {self.fileCount} ", end="\r", flush=True)
                self.lastActivity = now

    def finish(self):
        if self.verbosity > 0 and self.fileCount != self.totalCount:
            print(f"Loaded {self.totalCount} activities.")

class ConsoleLocationResolver(fitbgfo.BgLocationResolver):
    """
    Halper class to resolve locations in the background, showing progress
    on the console.
    """

    updatePeriodMs = 200

    def __init__(self, locationGroups, geoLocator, verbosity):
        self.verbosity = verbosity
        self.locationsResolved = 0
        self.totalNumberOfLocations = len(locationGroups)
        self.lastActivity = None
        super().__init__(locationGroups, geoLocator, self.locationResolved)

    def run(self):
        self.lastActivity = time.time()
        if self.verbosity > 0:
            print("Resolving locations ... ", end="\r", flush=True)
        self.start()
        self.wait()
        if self.verbosity > 0:
            print(f"Resolving locations ... {self.locationsResolved} done.")

    def locationResolved(self, location):
        self.locationsResolved += 1
        if self.verbosity > 1:
            now = time.time()
            if ((now - self.lastActivity) * 1000) >= ConsoleFileOpener.updatePeriodMs:
                print(f"Resolving locations ... {self.locationsResolved} / {self.totalNumberOfLocations}.", end="\r", flush=True)
                self.lastActivity = now

#
# Allow to run from the command line.
#

def run(activityFiles=None, useConfigFile=True, configFile=None, verbosity=0):
    # pylint: disable=import-outside-toplevel
    if activityFiles is None or len(activityFiles) == 0:
        raise Exception("No activity files provided.")
    app = App(useConfigFile, configFile)
    if verbosity > 0:
        app.setStatisticsCollector(fithttp.ConsoleDownloadStatistics())
    cfo = ConsoleFileOpener(activityFiles, verbosity)
    activities = cfo.run()
    app.setActivities(activities)
    clr = ConsoleLocationResolver(app.model.groupedActivities, app.model.geoLocator, verbosity)
    clr.run()
    app.start()
    if app.model.config["autoopen"]:
        print("Opening browser for \"" + app.url + "\".")
        webbrowser.open(app.url)
    else:
        print("Running at \"" + app.url + "\".")

    try:
        while True:
            time.sleep(1000)
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print("Oops: " + str(e))
    print("Stopping.")
    app.stop()
    app.close()

if __name__ == "__main__":
    if __package__ == "fitbrowser":
        from . import fitbrowser
    else:
        import fitbrowser
    fitbrowser.run(False)
