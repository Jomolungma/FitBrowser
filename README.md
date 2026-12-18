# Fit Browser

**Fit Browser** loads your fitness activities, allows you to browse them,
and renders their GPS tracks in your browser, with Google Maps integration,
so that you can see your running or cycling tracks on a map.

![Fit Browser Screenshot](https://raw.githubusercontent.com/Jomolungma/FitBrowser/main/Fit_Browser_Screenshot.jpg)
![Fit Browser Overview](https://raw.githubusercontent.com/Jomolungma/FitBrowser/main/Fit_Browser_Overview.jpg)
![Fit Browser Activity](https://raw.githubusercontent.com/Jomolungma/FitBrowser/main/Fit_Browser_Activity.jpg)

# Background

I got robbed! Once upon a time, I paid for a license of Sport Tracks,
a software that imported all of my activities into a local database,
and allowed me to browse them, and to see them on a map. Eventually,
the publisher introduced a new version where all activities were
uploaded to their cloud. I did not like that and kept using the
legacy software version. I had paid for a perpetual license, after all.
But then the publisher published a mandatory "security update", which
did nothing for security but first showed a big, red banner at the top
saying, "this software is discontinued." Then, the software refused to
import new activity files, rendering it useless. I'm not giving them
any more of my money! Instead, I rolled my own. For me, the standout
feature was the display of my running and cycling routes on a map,
so I focused on that.

# Quick Start

1. Start **Fit Browser**.
2. Load activities using `Open` from the File menu, or just drag
   and drop the activity file into the application.
3. Start the built-in Web server using `Start` from the `Server` menu.
4. Click on `Open URL in Browser` from the `Server` menu. This opens
   a new browser window showing your activities.

# Details

**Fit Browser** can read activities in the following formats:

- Garmin FIT files (`*.fit`). When I connect my Garmin Forerunner
  235 device to a PC, these files show up in the device's `ACTIVITY`
  folder.
- Garmin Training Center files (`*.tcx`).
- Sport Tracks Logbook files (`*.logbook3`).
- Apple Health data exported as XML files (`*.gpx`).
- ZIP files containing any combination of the above.

After loading an activity file, the GUI shows the word **Loaded** in green.
Now you can configure options or choose a filter, if you like. When you are
ready, you can click `Start` in the `Server` menu to start the built-in Web
server. The status will now show **Running** in green, and the status bar
will show the URL that you can now open in your Web browser. For
convenience, you can also use `Copy URL to Clipboard` or `Open URL in
Browser` from the `Server` menu.

# Web Views

## Home Page

After starting the Web server, you can point your browser to the URL
shown in the status bar, or simply click on `Open URL in Browser` in
the `Server` menu.

This "home page" shows:

- A map view showing all of your activities, grouped by location.
  Zooming in and clicking on a flag gives you a `Show activities`
  link that takes you to a `Location Page`, listing all
  activities around that location. Note that grouping is controlled
  by the `Group Radius` option, see `Options` above.
- An annual overview. This is a table that shows, for each year,
  a brief summary of the activities in that year, and the locations
  of those activities. You can click on the years to navigate to
  an `Annual Page`, or you can click on each location to navigate
  to a `Location Page` -- same as the markers in the map view.
- A filter form where you can filter activities by sport, date,
  distance, and/or location. Checking "With Location Only" only
  shows activities that have location information. Click `Apply`
  to apply these filter parameters. Click `Reset` to reset the
  filter to show all activities again.

## Annual Page

Annual pages show:

- A map view showing all of your activities in that year.
- Monthly overviews. Clicking any month takes you to the detailed
  list below. Clicking any location takes you to a `Location Page`.
- Details, a list of all individual activities in that year. Clicking
  on a link in the details takes you to an `Activity Page`.

## Location Page

Location pages show a detailed list of all activities near that
location, sorted by date. Clicking on a link takes you to an
`Activity Page`.

Again, grouping is controlled by the `Group Radius` option, see
`Options` above.

There is no map in this view because it is pointless to show a map
with a single location only.

## Activity Page

Activity pages show:

- A map showing the route of this activity, with kilometer markers.
- A table with splits, elevation difference and average heart rate
  (if available) for each kilometer.
- An elevation profile showing elevation over distance.

# Installation

**Fit Browser** runs wherever Python is available, including on Linux,
Windows, and MacOS.

- On Windows, you can download and run the `fitbrowser-<version>-windows.exe`
executable from the
[latest release](https://github.com/Jomolungma/FitBrowser/releases/latest).

- On any platform (including on Windows, if you do not want to or are
  not allowed to run foreign-built executables), first install
  [Python](https://python.org). Make sure to include both `pip` and
  `Tcl/Tk`. Then you can either:
  - Download the [fitbrowser Wheel](https://github.com/Jomolungma/FitBrowser/releases/latest)
    and run `pip install <whl file>` in a console, or
  - Use `pip install fitbrowser` in a console to install **Fit
    Browser** from the Python Package Index.
- Afterwards, you can run `fitbrowser` or `python -m fitbrowser` in a console.

**Fit Browser** uses two online services that are free to use, Google
Maps and Geonames.

## Google Maps

For Google Maps integration, you need a
[Maps Demo Key](https://developers.google.com/maps/documentation/javascript/demo-key)
from Google. This requires a personal Google account. No credit card or
other billing information is not necessary. You will not be charged.

In the **Fit Browser** user interface, go to `Google Maps ...` in the
`Options` menu and enter your Maps Demo Key.

The Maps Demo Key is subject to a daily limit of 100 "requests" per day,
which roughly translates to 100 **Fit Browser** page views per day, i.e.,
about 100 overview plus activity pages. If you use **Fit Browser** more
than that, the map will become unavailable until the next day.

Using commercial, billed, Google Maps API keys also works, of course.

## Geonames

[Geonames](https://www.geonames.org/) is used to look up place names
corresponding to GPS coordinates. You need to create a free account by
clicking on `Account` and `Create an account` in the top right corner.

After creating and confirming your account, go to `Geonames ...` in
the `Options` menu and enter your _User Name_ (**not** your email
address).

The Geonames API is also subject to unspecified daily limits. Since
**Fit Browser** groups locations into one and saves known locations
in a local cache, you are unlikely to hit those limits.

# The Menu

- `File`
  - `Open ...` Opens an activity. You can also choose multiple files at
    once to merge them.
  - `Close` Does the obvious. You can also use `Ctrl-w`.
  - `Exit` Does the obvious. You can also use `Ctrl-x`.
- `Filter`
  - `Apply Filter ...` Filters activities by sport, date, distance
    and/or location. This can be done after loading activities, but
    before starting the Web server.
  - `Reset` Resets the filter.
- `Server`
  - `Start` Starts the built-in Web server.
  - `Stop` Stops the built-in Web server.
  - `Copy URL to Clipboard` Copy the URL to the clipboard. You can then
    paste the URL into your favorite browser's address bar.
  - `Open URL in Browser` Starts your default browser, or opens a new
    tab in your default browser, and opens the activity overview.

# Options

The `Options` menu has the following options. Note that the `Options`
menu is disabled when the built-in Web server is running.

- `Autostart` Automatically start the built-in Web server immediately
  after loading an activity file.
- `Autoopen` Automatically open the activity overview page in a Web
  browser after starting the web server.
- `HTML` Options related to the HTML rendering.
- `With Location` When loading files, ignore activities without
  location information.
- `Style Sheet`
  - `Built-In` Use the built-in style sheet for formatting.
  - `Load ...` Use a separate CSS file for formatting messages.
  - `Save Template As ...` Save the built-in style sheet to a file
    for editing.
- `HTTP`
  - `Configure` Configure the host name and port number to use for the
    built-in Web server.
    - `Host Name` The host name to bind to. Using `localhost` as the
      host name is highly recommended. Using your actual host name
      might make the built-in Web server visible from your local
      network or even the entire world, depending on your firewall
      settings. Use at your own risk, if you know what you are doing.
      See the documenation for
      [http.server](https://docs.python.org/3/library/http.server.html).
    - `Port Number` The port number to bind to. When `0`, the built-in
      Web server automatically chooses an available port number at
      random, meaning that the URL for the built-in Web server will be
      different every time. When set to any other valid port number
      (between 1024 and 65535), the built-in Web server binds to the
      same address every time.
- `Google Maps`
  - `Enable` Enable Google Map view of activities and overview.
  - `Configure` Configures the Google Maps API key.
- `Geonames`
  - `Enable` Enable the use of [Geonames](https://www.geonames.org/)
    to look up place names from GPS coordinates.
  - `Configure` Configures Geonames integration:
    - `User Name` Your Geonames user name.
    - `Database` The Geonames database to use. See the `cities` parameter
      [here](https://www.geonames.org/export/web-services.html#findNearbyPlaceName).
    - `Cache Radius` The radius for the location cache, in kilometers. When a
      new location is within this radius of a known location, it is not looked
      up again.
- `Other` Configures miscellaneous other options.
  - `Group Radius` In the overview map, locations within this distance,
    in kilometers, of one another are grouped into a single location group,
    i.e., they will share the same marker on the activities overview map.

# Formatting

Formatting is controlled by a CSS Stylesheet. **Fit Browser** by default
uses a built-in stylesheet. If you want to modify formatting, you can
save the built-in stylesheet using `Save Template As ...` from the
`Options` menu, edit it, and then use `Load ...` to use your modified
style sheet instead.

# Configuration

Configuration options are stored in the JSON-formatted configuration
file `~/.fitBrowser`. On Windows, this file is typically located in
`c:\Users\<your user name>`.

**Fit Browser** might misbehave if this file is broken, or
if it references files (like the style sheet) that do not exist.
So if anything goes wrong, try deleting this file. It will then
be re-created from built-in default values.

# Command Line

When installed from the Wheel or using pip, you also get the
`fitbrowser-cli` command-line tool.

`fitbrowser-cli` can be used to run the web server from the command
line. It also reads the `~/.fitBrowser` configuration file and therefore
applies the same options configured in the GUI.

# Notes

**Fit Browser** processes your activity files locally, in memory, on
the fly.

The markers or routes are drawn locally, but Google knows what parts of
the world you are looking at because of the map tiles that your browser
loads from their servers.

Geonames will know the locations that **Fit Browser** is
looking up -- i.e., the start locations of your activities.

If the map does not show, then make sure that the Google Maps API key
is correct and that `Enable` for the `Google Maps` option is checked.
If the map was working and then disappears, it could also be that you
have exceeded your daily allowance under the limits of the Maps Demo Key.

If locations are shown as numerical latitude and longitude values,
then make sure that the Geonames user name is correct and that `Enable`
for the `Geonames` option is checked.

Some fitness devices allow you to select the sport (e.g., Running or
Cycling) for an activity. Other activities show up as "Moving."

The activity parsers, the Javascript code for Google Maps integration,
and the Geonames lookup were contributed by Claude.

The activity parsers were tested with a small number of personal files.
If your activity files fail to load properly, please create an issue
and attach your file.

