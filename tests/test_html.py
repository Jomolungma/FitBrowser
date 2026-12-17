import html5lib
from .dummyactivities import *
from .fittesthelpers import *

def checkHtmlPage(rg, url):
    hp = html5lib.HTMLParser(strict=True)
    hp.parse(generate(rg, url))

def checkSvg(rg, url):
    generate(rg, url)
    
def test_ActivitiesOverview():
    rg = makeTestResourceGenerator()
    checkHtmlPage(rg, "/index.html")

def test_AnnualPages():
    rg = makeTestResourceGenerator()
    count = 0
    year = rg.model.activities.calendar.getFirstYear()
    while year is not None:
        count = count + 1
        checkHtmlPage(rg, f"/{year:04d}.html")
        year = rg.model.activities.calendar.getNextYear(year)
    assert count > 0

def test_LocationPages():
    rg = makeTestResourceGenerator()
    count = 0
    for group in rg.model.groupedActivities:
        count = count + 1
        checkHtmlPage(rg, f"/location/{group.lat:.5f},{group.lng:.5f}.html")
    assert count > 0

def test_ActivityPages():
    rg = makeTestResourceGenerator()
    count = 0
    for activity in rg.model.activities:
        count = count + 1
        checkHtmlPage(rg, f"/activity/{activity.time().isoformat()}.html")
    assert count > 0

def test_ElevationProfiles():
    rg = makeTestResourceGenerator()
    count = 0
    for activity in rg.model.activities:
        if not activity.has_elevation_data():
            continue
        count = count + 1
        checkSvg(rg, f"/activity/{activity.time().isoformat()}.svg")
    assert count > 0
